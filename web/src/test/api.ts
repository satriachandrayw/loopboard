import { asServed } from './asServed'
import { fireEvent, within } from '@testing-library/react'
import { vi } from 'vitest'

export const json = (b: unknown, status = 200) => new Response(JSON.stringify(asServed(b)), { status })

// The paged /api/needs-you body for a bare list of rows: `limit`/`offset` slice it like the server does, and
// `decision` is attached from the fixture's `decision` field or null (the list carries decisions inline).
export function needsPage(all: Record<string, unknown>[], url: string, routes: Record<string, unknown> = {}) {
  const q = new URL(url, 'http://t').searchParams
  const offset = Number(q.get('offset') ?? 0)
  const limit = Number(q.get('limit') ?? all.length)
  // A row's decision is the fixture's own `decision`, else a stubbed GET /api/decisions/{code} (the server inlines it).
  const inline = (r: Record<string, unknown>) => {
    const code = r.reply_code
    const key = `/api/decisions/${code}`
    const h = typeof code === 'string' ? (routes[`GET ${key}`] ?? routes[key]) : undefined
    const stub = typeof h === 'function' ? (h as (u: string) => unknown)(`/api/decisions/${code}`) : h
    const body = stub instanceof Response ? null : stub
    return { decision: body ?? null, ...r }
  }
  const rows = all.slice(offset, offset + limit).map(inline)
  return { rows, total: all.length, to_answer: all.filter((r) => r.ask_kind !== 'later').length }
}

type Handler = unknown | ((url: string, init?: RequestInit) => unknown)

// Routes are keyed by "METHOD /path" or "/path" (any method); the query string is ignored.
// Unknown GETs answer [] and unknown writes answer {}.
export function stubApi(routes: Record<string, Handler>) {
  const f = vi.fn(async (u: string, init?: RequestInit) => {
    const path = String(u).split('?')[0]
    const method = init?.method ?? 'GET'
    const h = routes[`${method} ${path}`] ?? routes[path]
    if (h === undefined) return json(method === 'GET' ? [] : {})
    const v = typeof h === 'function' ? await (h as (u: string, i?: RequestInit) => unknown)(String(u), init) : h
    if (v instanceof Response) return v
    if (path === '/api/needs-you' && Array.isArray(v)) return json(needsPage(v, String(u), routes))
    return json(v)
  })
  vi.stubGlobal('fetch', f)
  return f
}

export const urls = (f: ReturnType<typeof stubApi>) => f.mock.calls.map((c) => String(c[0]))
export const posts = (f: ReturnType<typeof stubApi>) =>
  f.mock.calls.filter((c) => c[1]?.method === 'POST').map((c) => ({ url: String(c[0]), body: JSON.parse(String(c[1]!.body)) }))

export function mockMatchMedia(narrow: boolean) {
  vi.stubGlobal('matchMedia', (q: string) => ({
    matches: narrow, media: q, addEventListener() {}, removeEventListener() {},
    addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false,
  }))
}

export const PROJECTS = [
  { id: 1, key: 'DEMO', name: 'Demo', created_at: 1 },
  { id: 2, key: 'SAMPLE', name: 'Sample', created_at: 1 },
]

const COLS = [['backlog', 'Backlog'], ['todo', 'Todo'], ['in_progress', 'In progress'], ['review', 'Review'], ['done', 'Done']]

export const epicCard = (id: number, column: string, extra: Record<string, unknown> = {}) => ({
  id, key: `DEMO-E${id}`, title: `Epic ${id}`, goal: null, project_key: 'DEMO', column, stage: 'build',
  progress: { done: 0, total: 1 }, owner: null, waiting_on: 'agent:a', waiting_since: 1, stalled: false,
  flags: [], review_owner: null, ...extra,
})

export function board(cards: Record<string, unknown[]> = {}, reviewCount?: number) {
  return {
    columns: COLS.map(([c, label]) => {
      const count = c === 'review' && reviewCount !== undefined ? reviewCount : (cards[c]?.length ?? 0)
      return { column: c, label, count, warn: c === 'review' && count >= 4, cards: cards[c] ?? [] }
    }),
  }
}

export const taskView = (n: number, status: string, extra: Record<string, unknown> = {}) => asServed({
  id: n, key: `DEMO-${n}`, type: 'task', summary: `Task ${n}`, description: 'What it is.', goal: null, labels: [],
  acceptance_criteria: [], done_when: 'It is live.',
  project_key: 'DEMO', epic_key: 'DEMO-E1', status, flags: [], reason: 'Moved by hand', priority: 'medium',
  owner: 'coder', waiting_on: 'agent:coder', waiting_since: 1, stalled: false, refs: [], reporter: 'owner',
  links_summary: {}, last_activity_at: 1, ...extra,
})

export const tasksBoard = (lanes: { epic: { key: string; title: string; progress: { done: number; total: number } } | null;
  tasks: Record<string, unknown[]> }[]) => ({
  project: 'DEMO', columns: ['todo', 'in_progress', 'review', 'done'],
  lanes: lanes.map((l) => ({ epic: l.epic, tasks: { todo: [], in_progress: [], review: [], done: [], ...l.tasks } })),
})

// A GET /api/projects/{key}/status body with one item in each part.
export const projectStatus = (key = 'DEMO', name = 'Demo') => ({
  project: { key, name }, forget_days: 7,
  headline: { moving: 1, waits_on_you: 0, forgotten: 1, top_epic: { key: `${key}-E1`, title: 'Epic 1', count: 1 } },
  needs: [], update: [{ key: `${key}-2`, text: 'It moved.', at: 1, by: 'bot' }], more_moved: 0,
  forgotten: [{ epic: { key: `${key}-E1`, title: 'Epic 1' }, count: 1, oldest_at: 1, tasks: [{ key: `${key}-1`, summary: 'Old', last_at: 1 }] }],
  not_started: [], release: 0, parked_epics: 0, not_live: { waiting: 0, in_release: 0, open: 0, since: null },
})

// matchMedia answering min-width / max-width queries for a given viewport width.
export function mockWidth(px: number) {
  vi.stubGlobal('matchMedia', (q: string) => {
    const min = /min-width:\s*(\d+)px/.exec(q)
    const max = /max-width:\s*(\d+)px/.exec(q)
    const matches = (!min || px >= Number(min[1])) && (!max || px <= Number(max[1]))
    return { matches, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
      onchange: null, dispatchEvent: () => false }
  })
}

export const needsRow = (ref: string, ask_kind: string, extra: Record<string, unknown> = {}) => ({
  kind: 'task', id: Number(ref.split('-').pop()) || 1, ref, title: `Title ${ref}`, project_key: 'DEMO', epic_key: 'DEMO-E1',
  url: null, waiting_on: 'human:owner', waiting_since: 1, reasons: ['waiting on you'], ask_kind,
  question: `Question ${ref}?`, answer_how: 'Reply to your agent:', reply_code: `go ${ref}`, context: `Context ${ref}.`,
  auto: false, missing_question: false, items: null, ...extra,
})

// Opens a Needs you row's answer part (design F: the form is behind the row's Answer, or Review on a Release row).
export function openRow(li: HTMLElement): HTMLElement {
  fireEvent.click(within(li).getByRole('button', { name: /^(Answer|Review)$/ }))
  return li
}
