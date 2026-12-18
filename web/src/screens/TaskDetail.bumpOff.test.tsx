// The bump box (issue #30) ships switched off: while /api/health carries no `bump_enabled`, the task page renders
// exactly as on `main` before the bump. The snapshot file was recorded by running this same file on `main`, so a
// change to any of these pages while switched off fails here. Re-recorded with loopboard#55, which moves the task's
// actions and details onto the page whatever the switches say.
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TaskDetail from './TaskDetail'
import { resetAnswerFlag } from '../answerFlag'
import { resetNudgeFlag } from '../nudgeFlag'
import { clearToken } from '../token'
import { mockWidth, stubApi, taskView } from '../test/api'

const NOW = 1_800_000_000_000
beforeEach(() => { clearToken(); resetNudgeFlag(); resetAnswerFlag(); vi.useFakeTimers({ toFake: ['Date'], now: NOW }) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); resetNudgeFlag(); resetAnswerFlag() })

const link = (id: number, source: string, title: string, category: string, extra: Record<string, unknown> = {}) => ({
  id, ref: `${source}:${id}`, source, external_id: String(id), title, url: `https://x.test/${id}`, status_category: category,
  category, owner: null, waiting_on: null, last_activity_at: 1_799_990_000, merged_at: null, live_at: null, stalled: false,
  ...extra,
})
const task = (extra: Record<string, unknown>) => ({
  ...taskView(41, 'todo', { summary: 'Fix the copy', goal: 'Short copy.', waiting_on: 'agent:builder', stalled: true,
    reason: 'Stalled: no change for 30 days' }),
  merged_into: null, done_confirmed_at: null, created_at: 1_790_000_000, updated_at: 1_790_000_000, links: [],
  ask: null, decisions: [], events: [],
  activity: [{ type: 'event', id: 1, at: 1_790_000_000, actor: 'owner', via: 'api', kind: 'task.created', payload: {} }],
  activity_total: 1, ...extra,
})
const none = { runner: null, target: null, tracked_only: false, source_url: null, review: null, can_send: true, messages: [] }
const nudgeRow = { id: 3, runner: 'hermes', kind: 'comment', target: 'kanban:t_9', pr: null, pr_url: null, relay: null,
  task_key: 'DEMO-41', task_summary: 'Fix the copy', decision_code: null, text: 'Earlier note', created_by: 'human:o',
  created_at: 1_799_000_000, delivered_at: null, delivered_evidence: null, acted_at: null, acted_evidence: null, reply: null,
  task_criteria: [], state: 'queued' }

// The pages the bump is about, each with the Worker's switched-off answers.
const CASES: [string, Record<string, unknown>, unknown][] = [
  ['no record', task({}), none],
  ['github issue, unknown agent', task({ waiting_on: 'agent:ghostbot',
    links: [link(9, 'github-issues', 'Triage it', 'backlog', { waiting_on: 'agent:ghostbot' })] }), none],
  ['paperclip', task({ waiting_on: 'agent:planner', links: [link(5, 'paperclip', 'Paper work', 'in_progress')] }),
    { ...none, tracked_only: true, source_url: 'https://x.test/5' }],
  ['card', task({ links: [link(7, 'kanban', 'Card work', 'in_progress', { owner: 'agent:builder' })] }),
    { ...none, runner: 'hermes', target: 'kanban:7', messages: [nudgeRow] }],
]

it('test_switched_off_task_pages_match_main', async () => {
  for (const width of [390, 1133]) {
    for (const nudge of [true, undefined]) {
      for (const [name, t, q] of CASES) {
        resetNudgeFlag()
        mockWidth(width)
        stubApi({
          'GET /api/tasks/DEMO-41': t, 'GET /api/tasks/DEMO-41/messages': q,
          '/api/epics/DEMO-E1': { epic: { key: 'DEMO-E1', title: 'Risk check', goal: 'A public lookup.' } },
          '/api/health': { ok: true, principal: 'owner', ...(nudge ? { nudge_enabled: true } : {}) },
        })
        render(<TaskDetail taskKey="DEMO-41" />)
        await screen.findByRole('heading', { level: 1, name: 'Fix the copy' })
        for (let i = 0; i < 4; i++) await new Promise((done) => setTimeout(done, 25)) // every read lands
        expect(document.querySelector('.task-page')!.outerHTML).toMatchSnapshot(`${name} · ${width} · nudge ${nudge ?? 'off'}`)
        cleanup()
      }
    }
  }
})
