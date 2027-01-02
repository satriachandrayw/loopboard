import { expect, it } from 'vitest'
import { rowSign, SIGN_ORDER } from './rowSign'
import { taskView } from './test/api'
import type { TaskView } from './types'

const NOW = 1_800_000_000
const t = (status: string, extra: Record<string, unknown> = {}) =>
  ({ ...taskView(1, status, { last_activity_at: NOW - 600, ...extra }) }) as unknown as TaskView
const beat = (state: string, ago: number, extra: Record<string, unknown> = {}) =>
  ({ agent_state: { state, agent: 'coder', beat_at: NOW - ago, note: null, ...extra } })
const booked = { wait: { what: 'the nightly build', until: NOW + 3600, event: null, state: 'booked' } }
const queued = { note: { state: 'queued', runner: 'hermes', at: NOW - 30 } }
const delivered = { note: { state: 'delivered', runner: 'hermes', at: NOW - 360 } }
const merging = { pending: { kind: 'merge', state: 'delivered', runner: 'hermes', at: NOW - 600 } }
const sign = (v: TaskView) => rowSign(v, NOW)

it('test_each_kind_has_its_sign_in_the_words_in_use', () => {
  const cases: [TaskView, string, string][] = [
    [t('review', { waits_on_you: true, ...merging }), 'pending', 'Merge sent to Hermes at 14:50 · waiting for its answer'],
    [t('todo', { waits_on_you: true }), 'you', 'On you'],
    [t('todo', { stalled: true }), 'stalled', 'Stalled'],
    [t('todo', beat('working', 2 * 3600)), 'quiet', 'Quiet 2 h · Coder'],
    [t('todo', beat('working', 60)), 'working', 'Working · Coder'],
    [t('todo', queued), 'note', 'Note queued'], // no card or ask of Hermes: no runner is named (#77)
    [t('todo', { ...queued, links_summary: { kanban: { count: 1, state: 'todo' } } }), 'note', 'Queued for Hermes'],
    [t('todo', { ...queued, links_summary: { 'hermes-asks': { count: 1, state: 'todo' } } }), 'note', 'Queued for Hermes'],
    [t('todo', { note: { ...queued.note, runner: 'orca' } }), 'note', 'Queued for Orca'],
    [t('todo', delivered), 'note', 'Delivered to Coder · 6m'],
    [t('todo', booked), 'waiting', 'Next check 16:00 today · the nightly build'],
    [t('in_progress', beat('not_working', 600)), 'not_working', 'Not working · Coder'],
    [t('todo', { not_started: true, waiting_on: null, stalled: true }), 'not_started', 'Not started'],
    [t('review', { flags: ['awaiting_confirmation'], waits_on_you: true }), 'confirm', 'awaiting your confirmation'],
  ]
  for (const [v, kind, text] of cases) expect([sign(v)?.kind, sign(v)?.text]).toEqual([kind, text])
  expect(new Set(cases.map(([v]) => sign(v)!.kind))).toEqual(new Set(SIGN_ORDER))
})

it('test_a_plain_todo_and_finished_work_show_none', () => {
  expect(sign(t('todo'))).toBeNull()
  expect(sign(t('in_progress'))).toBeNull()  // the status column already says it
  expect(sign(t('todo', { waiting_on: 'human:owner', waits_on_you: false }))).toBeNull()  // nothing to answer
  expect(sign(t('done'))).toBeNull()
  // done and stored so (a linked card decided it): the confirm too
  expect(sign(t('done', { flags: ['awaiting_confirmation'] }))!.kind).toBe('confirm')
  expect(sign(t('canceled', queued))).toBeNull()
})

it('test_the_most_urgent_sign_wins', () => {
  expect(sign(t('todo', { waits_on_you: true, ...queued, ...beat('working', 60) }))!.text).toBe('On you')
  expect(sign(t('todo', { waits_on_you: true, stalled: true }))!.text).toBe('On you · stalled')
  expect(sign(t('todo', { stalled: true, ...beat('working', 60) }))!.kind).toBe('stalled')
  expect(sign(t('todo', { ...queued, ...beat('working', 60) }))!.kind).toBe('working')
  expect(sign(t('todo', { ...queued, ...booked }))!.kind).toBe('note')
  expect(sign(t('todo', { ...delivered, ...beat('not_working', 600) }))!.kind).toBe('note')
  // a review action in flight (#57): before On you, unless he was asked something after it; else after a working run
  expect(sign(t('todo', { waits_on_you: true, stalled: true, ...merging }))!.kind).toBe('pending')
  expect(sign(t('todo', { waits_on_you: true, ...merging,
    decision_ask: { reply_code: 'D-1', question: 'Override?', asked_at: NOW - 60, open: 1 } }))!.text).toBe('On you')
  expect(sign(t('todo', { ...merging, ...beat('working', 60) }))!.kind).toBe('working')
  expect(sign(t('todo', { ...merging, ...queued }))!.kind).toBe('pending')
  // a parked task never shows as stalled
  expect(sign(t('todo', { stalled: true, parked: true }))).toBeNull()
})

it('test_the_agent_is_named_and_a_link_only_marker_counts', () => {
  // no heartbeat yet: an Orca or Kanban link in progress is Running, named by the agent the task waits on
  expect(sign(t('todo', { links_summary: { kanban: { count: 1, state: 'running' } } }))!.text).toBe('Running · Coder')
  expect(sign(t('todo', { links_summary: { orca: { count: 2, state: 'done', states: [{ state: 'running', count: 1 }, { state: 'done', count: 1 }] } } }))!.text)
    .toBe('Running · Coder')
  expect(sign(t('todo', { links_summary: { kanban: { count: 1, state: 'todo' } } }))!.text).toBe('Not running · Coder')
  // a GitHub PR alone is no agent
  expect(sign(t('todo', { links_summary: { github: { count: 1, state: 'open' } } }))).toBeNull()
  // the heartbeat's agent beats the stored waiter; no agent at all: the word alone
  expect(sign(t('todo', { ...beat('working', 60, { agent: 'planner' }) }))!.text).toBe('Working · Planner')
  expect(sign(t('todo', { waiting_on: null, agent_state: { state: 'working', agent: null, beat_at: NOW, note: null } }))!.text).toBe('Working')
  // a note delivered with no agent named: the runner
  expect(sign(t('todo', { waiting_on: null, ...delivered }))!.text).toBe('Delivered to Hermes · 6m')
})

it('test_colours_follow_whose_turn_it_is', () => {
  // amber only for his turn, red only for stalled or quiet
  const look = (v: TaskView) => [sign(v)!.look, sign(v)!.tone ?? null]
  expect(look(t('todo', { waits_on_you: true }))).toEqual(['flag-you', null])
  expect(look(t('done', { flags: ['awaiting_confirmation'] }))).toEqual(['flag-you', null])
  expect(look(t('todo', { stalled: true }))).toEqual(['flag-red', null])
  expect(look(t('todo', beat('working', 2 * 3600)))).toEqual(['marker', 'quiet'])
  expect(look(t('todo', queued))).toEqual(['marker', 'note-queued'])
  expect(look(t('todo', delivered))).toEqual(['marker', 'note-delivered'])
})

it('test_a_waiting_task_says_it_even_with_nothing_booked_and_a_stalled_one_when_its_check_was', () => {
  const wait = (until: number | null, state: string) => ({ wait: { what: 'the bank answers', until, event: null, state } })
  expect(rowSign(t('waiting', wait(null, 'none')), NOW)!.text).toBe('Nothing scheduled · the bank answers')
  expect(rowSign(t('waiting', { ...wait(NOW - 5 * 3600, 'overdue'), stalled: true }), NOW)!.text).toMatch(/^Stalled · check was due /)
})
