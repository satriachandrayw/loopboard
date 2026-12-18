// Each open question once on the epic page (loopboard#57): under its task's row. The brief's "needs your input" list,
// its Next and Last, the Decisions panel and the Activity point at it instead of saying it again; a question no row
// shows (no task, a task in another epic) still shows once.
import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import EpicDetail from './EpicDetail'
import { resetAnswerFlag } from '../answerFlag'
import { resetNoteConfig } from '../noteLinks'
import { clearToken } from '../token'
import { board, epicCard, mockWidth, PROJECTS, stubApi, taskView } from '../test/api'

const SENT = 1_797_594_675
const NOW = SENT + 3600
beforeEach(() => {
  clearToken(); resetAnswerFlag(); resetNoteConfig()
  vi.useFakeTimers({ toFake: ['Date'], now: NOW * 1000 })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers() })

const Q_MERGE = 'AcmeHub #44 is blocked only because CI is down. Merge it with an admin override?'
const Q_CARD = 'The face reader card is stuck in review for 1 day: review it'
const Q_COLOUR = 'Which colour for the badge?'
const Q_EPIC = 'Ship the epic on Friday?'
const Q_ELSEWHERE = 'Rename the AcmeHub app before launch?'
const QUESTIONS = [Q_MERGE, Q_CARD, Q_COLOUR, Q_EPIC, Q_ELSEWHERE]

const decision = (id: number, code: string, question: string, task_key: string | null, status = 'open', extra = {}) => ({
  id, reply_code: code, question, status, task_key, asked_at: SENT + id, options: ['a: yes', 'b: no'], pick: 'a', target: null,
  answer: status === 'open' ? null : 'a: yes', answered_by: status === 'open' ? null : 'owner', answered_via: null,
  answered_at: null, outcome_evidence: null, ...extra })

const tasks = [
  // the task the decision about the merge names (another task than the merge): listed first, the question still
  // goes under the merge it follows
  taskView(6, 'todo', { summary: 'Send the measurement', waiting_on: 'human:owner', waits_on_you: true,
    decision_ask: { reply_code: 'D-12', question: Q_MERGE, asked_at: SENT + 117, open: 1 } }),
  // the merge he sent, and the question Hermes asked about it since (its own row folded in by the Worker)
  taskView(1, 'review', { summary: 'Fix the copy', waiting_on: 'human:owner', waits_on_you: true,
    pending: { kind: 'merge', state: 'delivered', runner: 'hermes', at: SENT,
      follow_ups: [{ code: 'D-12', question: Q_MERGE, asked_at: SENT + 117, ask_task: 'DEMO-9' }] },
    decision_ask: { reply_code: 'D-12', question: Q_MERGE, asked_at: SENT + 117, open: 1 } }),
  // a question task: its summary is the question
  taskView(2, 'todo', { summary: Q_CARD, waiting_on: 'human:owner', waits_on_you: true }),
  // a task with a decision of its own, worded apart from its summary
  taskView(3, 'in_progress', { summary: 'Paint the badge', waiting_on: 'human:owner', waits_on_you: true,
    decision_ask: { reply_code: 'D-20', question: Q_COLOUR, asked_at: SENT + 300, open: 1 } }),
]
const decisions = [
  decision(300, 'D-20', Q_COLOUR, 'DEMO-3'),
  decision(117, 'D-12', Q_MERGE, 'DEMO-6'),
  decision(50, 'D-30', Q_EPIC, null), // on the epic, no task
  decision(40, 'D-9', 'Use the old logo?', 'DEMO-2', 'answered'),
]
const epic = {
  id: 1, key: 'DEMO-E1', title: 'Epic', project_key: 'DEMO', column: 'in_progress', stage: 'build',
  progress: { done: 0, total: 3 }, owner: null, waiting_on: 'agent:coder', waiting_since: 1, stalled: false,
  flags: ['blocked_needs_input'], review_owner: 'human', goal: null, next_step: null,
  needs_input: [
    { task_key: 'DEMO-1', kind: 'question', text: Q_MERGE, source: null, ref: null, url: null },
    { task_key: 'DEMO-2', kind: 'question', text: Q_CARD, source: null, ref: null, url: null },
    // a question task the page does not list (it sits in Backlog here): the brief keeps it
    { task_key: 'DEMO-4', kind: 'question', text: Q_ELSEWHERE, source: null, ref: null, url: null },
    { task_key: 'DEMO-5', kind: 'pr', text: 'PR #8 waiting for your review', source: 'github', ref: 'demo/shop#8', url: null },
  ],
  next_up: { kind: 'ask', task_key: 'DEMO-2', title: Q_CARD, ask: { kind: 'question', text: Q_CARD, url: null, ref: null, source: null } },
}
const backlogged = taskView(4, 'todo', { summary: 'Rename the app', in_backlog: true })
// the question task's own creation (its title is the question), newest: it is the brief's Last too
const created = { type: 'event', id: 7, at: NOW - 60, actor: 'hermes-asks', via: 'ingest', kind: 'item.created', task_key: 'DEMO-2',
  payload: { source: 'hermes-asks', external_id: 'D-40', title: Q_CARD },
  item: { source: 'hermes-asks', external_id: 'D-40', title: Q_CARD, url: null } }
const activity = [created, ...decisions.map((d) => ({ type: 'decision', at: d.asked_at, ...d }))]

function open(width: number) {
  mockWidth(width)
  stubApi({
    '/api/epics/DEMO-E1': { epic, tasks: [...tasks, backlogged, taskView(5, 'review', { summary: 'Ship the PR', waiting_on: 'human:owner', waits_on_you: true })],
      decisions, events: [], activity, last: activity[0] },
    '/api/projects': PROJECTS,
    '/api/board': board({ in_progress: [epicCard(1, 'in_progress', { title: 'Epic' })] }),
  })
  render(<EpicDetail epicKey="DEMO-E1" />)
}
const times = (text: string, q: string) => text.split(q).length - 1
const row = (key: string) => document.querySelector<HTMLElement>(`.et-row[data-key="${key}"]`)!

it('test_each_open_question_shows_once_under_its_task', async () => {
  for (const width of [390, 1440]) {
    open(width)
    await screen.findByText('Fix the copy')
    const page = document.querySelector('main')!.textContent!
    for (const q of QUESTIONS) expect([q, times(page, q)]).toEqual([q, 1])
    // where each one is
    expect([...row('DEMO-1').querySelectorAll('.et-ask')].map((x) => x.textContent)).toEqual([`D-12: ${Q_MERGE}`])
    expect(row('DEMO-2').querySelector('.et-summary')!.textContent).toBe(Q_CARD)
    expect(row('DEMO-2').querySelector('.et-ask')).toBeNull()
    expect(row('DEMO-6').querySelector('.et-ask')).toBeNull()
    expect([...row('DEMO-3').querySelectorAll('.et-ask')].map((x) => x.textContent)).toEqual([`D-20: ${Q_COLOUR}`])
    cleanup()
  }
})

it('test_the_brief_and_the_panels_point_at_it', async () => {
  open(1440)
  await screen.findByText('Fix the copy')
  const brief = document.querySelector<HTMLElement>('.epic-brief')!
  // the list keeps what no row and no panel shows: the unlisted task's question and the PR
  expect([...brief.querySelectorAll('.needs-input li .ni-text')].map((x) => x.textContent)).toEqual([Q_ELSEWHERE, 'PR #8 waiting for your review'])
  expect(brief.textContent).toMatch(/5 tasks wait on you/) // the pointer to the rows
  const next = [...brief.querySelectorAll('.brief-row')].find((r) => r.querySelector('dt')!.textContent === 'Next')!
  expect(next.querySelector('a')!.textContent).toBe('Answer the question on DEMO-2')
  const last = [...brief.querySelectorAll('.brief-row')].find((r) => r.querySelector('dt')!.textContent === 'Last')!
  expect(last.textContent).not.toContain(Q_CARD)
  expect(document.querySelector('.td-activity')!.textContent).toContain('D-40 added')
  // the Decisions panel: the open decision no row shows, the answered one, and where the others are
  const panel = screen.getByRole('region', { name: 'Decisions' })
  expect(within(panel).getByText('2 open questions show under their tasks in Tasks')).toBeTruthy()
  expect([...panel.querySelectorAll('.side-dec-q')].map((x) => x.textContent)).toEqual([`D-30 ${Q_EPIC}`, 'D-9 Use the old logo?'])
  expect(panel.querySelector('.panel-h')!.textContent).toContain('3 open · 1 answered') // the counts still cover all
  // the Activity names each open decision by its code
  const acts = document.querySelector('.td-activity')!.textContent!
  for (const code of ['D-20', 'D-12', 'D-30']) expect(acts).toContain(`${code} asked`)
  expect(acts).toContain('D-9 answered')
})
