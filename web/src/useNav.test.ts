import { renderHook, waitFor, act } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { REFRESH_EVENT, nowSeconds } from './format'
import { board, epicCard, json, needsRow, PROJECTS, stubApi } from './test/api'
import { useNav } from './useNav'

const DAY = 86400
const unfiled = (id: number, ageDays: number, extra: Record<string, unknown> = {}) => ({
  id, source: 'github', external_id: String(id), title: `Item ${id}`, url: null, owner: null, waiting_on: null,
  last_activity_at: nowSeconds() - ageDays * DAY, project_key: 'DEMO', status_category: 'todo', category: 'todo',
  merged_at: null, live_at: null, ...extra,
})

afterEach(() => { window.location.hash = '' })

it('test_inbox_count_is_needs_plus_unfiled', async () => {
  stubApi({
    '/api/needs-you': [needsRow('DEMO-1', 'decide'), needsRow('DEMO-2', 'confirm'), needsRow('DEMO-3', 'later')],
    '/api/unfiled': [unfiled(1, 1), unfiled(2, 15)],
    '/api/stalled': [{ kind: 'task', id: 1, ref: 'DEMO-1' }],
  })
  const { result } = renderHook(() => useNav())
  await waitFor(() => expect(result.current.inbox).toBe(3))
  expect(result.current).toMatchObject({ needs: 2, unfiled: 1, stalled: 1 })
})

it('test_open_count_uses_board_columns', async () => {
  stubApi({
    '/api/projects': PROJECTS,
    '/api/board': board({
      todo: [epicCard(1, 'todo')], in_progress: [epicCard(2, 'in_progress')], review: [epicCard(3, 'review')],
      backlog: [epicCard(4, 'backlog')], done: [epicCard(5, 'done')],
    }),
  })
  const { result } = renderHook(() => useNav())
  await waitFor(() => expect(result.current.projects).not.toBeNull())
  const [demo, sample] = result.current.projects!
  expect(demo).toMatchObject({ key: 'DEMO', open: 3, parked: 1, done: 1 })
  expect(demo.epics.map((e) => e.key)).toEqual(['DEMO-E1', 'DEMO-E2', 'DEMO-E3', 'DEMO-E4', 'DEMO-E5'])
  expect(sample).toMatchObject({ key: 'SAMPLE', open: 0, parked: 0, done: 0, epics: [] })
})

it('test_failed_count_hides_only_its_badge', async () => {
  stubApi({
    '/api/needs-you': json({}, 500),
    '/api/unfiled': [unfiled(1, 1)],
    '/api/stalled': [],
  })
  const { result } = renderHook(() => useNav())
  await waitFor(() => expect(result.current.unfiled).toBe(1))
  expect(result.current.needs).toBeNull()
  expect(result.current.inbox).toBeNull()
  expect(result.current.stalled).toBe(0)
})

it('test_counts_refresh_on_write_event', async () => {
  let n = 0
  stubApi({ '/api/stalled': () => (++n > 1 ? [{}, {}] : [{}]) })
  const { result } = renderHook(() => useNav())
  await waitFor(() => expect(result.current.stalled).toBe(1))
  act(() => { window.dispatchEvent(new Event(REFRESH_EVENT)) })
  await waitFor(() => expect(result.current.stalled).toBe(2))
})

it('test_evidence_count_is_its_own_not_in_the_inbox_count', async () => {
  stubApi({
    '/api/needs-you': [needsRow('DEMO-1', 'decide')],
    '/api/unfiled': [unfiled(1, 1)],
    '/api/evidence': { counts: { backlog: 1, ready: 2, in_progress: 3, review: 4 }, rows: [] },
  })
  const { result } = renderHook(() => useNav())
  await waitFor(() => expect(result.current.evidence).toBe(10))
  expect(result.current.inbox).toBe(2)
})

it('test_failed_evidence_read_hides_only_its_count', async () => {
  stubApi({ '/api/needs-you': [needsRow('DEMO-1', 'decide')], '/api/unfiled': [], '/api/evidence': json({}, 500) })
  const { result } = renderHook(() => useNav())
  await waitFor(() => expect(result.current.inbox).toBe(1))
  expect(result.current.evidence).toBeNull()
})
