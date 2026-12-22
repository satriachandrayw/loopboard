// A note on a task waiting for his Confirm done (issue #36) ships behind both Worker switches: while /api/health
// lacks `nudge_enabled` or `bump_enabled`, the task page and the Needs you row render exactly as on `main`. The
// snapshot file was recorded by running this same file on `main`, so a change to these pages while switched off fails.
// Re-recorded with loopboard#55, which moves the task's actions and details onto the page whatever the switches say.
// The rows were re-recorded with design F's Needs you row (loopboard#18); the pages did not move.
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NeedsYou from './NeedsYou'
import TaskDetail from './TaskDetail'
import { resetAnswerFlag } from '../answerFlag'
import { resetNudgeFlag } from '../nudgeFlag'
import { clearToken } from '../token'
import { mockWidth, needsRow, stubApi, taskView } from '../test/api'

const NOW = 1_800_000_000_000
beforeEach(() => { clearToken(); resetNudgeFlag(); resetAnswerFlag(); vi.useFakeTimers({ toFake: ['Date'], now: NOW }) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); resetNudgeFlag(); resetAnswerFlag() })

const HOW = 'Press Confirm done, or tell your agent what is missing.'
const confirmAsk = { ask_kind: 'confirm', question: 'The agent says this is done. Is it?', answer_how: HOW,
  reply_code: null, auto: true, missing_question: false, url: null }
const link = (id: number, source: string, title: string, category: string) => ({
  id, ref: `${source}:${id}`, source, external_id: String(id), title, url: `https://x.test/${id}`, status_category: category,
  category, owner: null, waiting_on: null, last_activity_at: 1_799_990_000, merged_at: null, live_at: null, stalled: false,
})
const task = (extra: Record<string, unknown>) => ({
  ...taskView(41, 'review', { summary: 'Fix the copy', goal: 'Short copy.', waiting_on: 'agent:builder', stalled: true,
    flags: ['awaiting_confirmation'], reason: 'Done by an agent; waiting for a human to confirm', waits_on_you: true }),
  merged_into: null, done_confirmed_at: null, created_at: 1_790_000_000, updated_at: 1_790_000_000, links: [],
  ask: confirmAsk, decisions: [], events: [],
  activity: [{ type: 'event', id: 1, at: 1_790_000_000, actor: 'owner', via: 'api', kind: 'task.created', payload: {} }],
  activity_total: 1, ...extra,
})
const none = { runner: null, target: null, tracked_only: false, source_url: null, review: null, can_send: true, messages: [] }

// Tasks waiting for his confirm, each with the Worker's switched-off answer.
const CASES: [string, Record<string, unknown>, unknown][] = [
  ['no record', task({}), none],
  ['no agent named', task({ waiting_on: 'human:owner' }), none],
  ['canceled card', task({ links: [link(7, 'kanban', 'Card work', 'canceled')] }),
    { ...none, runner: 'hermes', target: 'kanban:7' }],
]
// Every combination with one switch off.
const SWITCHES: [string, Record<string, boolean>][] = [
  ['both off', {}], ['nudge only', { nudge_enabled: true }], ['bump only', { bump_enabled: true }],
]
const settle = async () => { for (let i = 0; i < 4; i++) await new Promise((done) => setTimeout(done, 25)) }

it('test_switched_off_confirm_pages_match_main', async () => {
  for (const width of [390, 1133]) {
    for (const [sw, flags] of SWITCHES) {
      for (const [name, t, q] of CASES) {
        resetNudgeFlag()
        mockWidth(width)
        stubApi({
          'GET /api/tasks/DEMO-41': t, 'GET /api/tasks/DEMO-41/messages': q,
          '/api/epics/DEMO-E1': { epic: { key: 'DEMO-E1', title: 'Risk check', goal: 'A public lookup.' } },
          '/api/health': { ok: true, principal: 'owner', ...flags },
        })
        render(<TaskDetail taskKey="DEMO-41" />)
        await screen.findByRole('heading', { level: 1, name: 'Fix the copy' })
        await settle()
        expect(document.querySelector('.task-page')!.outerHTML).toMatchSnapshot(`${name} · ${width} · ${sw}`)
        cleanup()
      }
    }
  }
}, 20_000) // 24 page renders in one test: over the 5 s default under a loaded host

it('test_switched_off_confirm_rows_match_main', async () => {
  const row = needsRow('DEMO-41', 'confirm', { title: 'Fix the copy', question: confirmAsk.question, reply_code: null,
    reasons: ['awaiting your confirmation'], answer_how: HOW, waiting_on: 'agent:builder' })
  for (const width of [390, 1440]) {
    for (const [sw, flags] of SWITCHES) {
      resetNudgeFlag()
      mockWidth(width)
      // wide: the split shows the first row's task page beside the list
      stubApi({ '/api/needs-you': [row], '/api/health': { ok: true, principal: 'owner', ...flags },
        'GET /api/tasks/DEMO-41': task({}), 'GET /api/tasks/DEMO-41/messages': none })
      render(<NeedsYou />)
      await screen.findByText('Fix the copy')
      await settle()
      expect(document.querySelector('li.card.ask')!.outerHTML).toMatchSnapshot(`row · ${width} · ${sw}`)
      cleanup()
    }
  }
})
