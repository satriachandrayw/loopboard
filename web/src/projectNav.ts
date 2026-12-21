// Navigation D2 (GitHub issue #41): the last project opened (the Projects tab opens its status) and what the Epics
// list says about each epic. The Projects tab has its own memory: `loopboard.project` (project.ts) is the board's
// filter, and writing it on every visit would filter All work too.
import { useSyncExternalStore } from 'react'
import type { ProjectEpic } from './types'

const KEY = 'loopboard.lastProject'
const listeners = new Set<() => void>()

export const getLastProject = (): string => localStorage.getItem(KEY) ?? ''

export function rememberProject(key: string): void {
  if (!key || key === getLastProject()) return
  localStorage.setItem(KEY, key)
  listeners.forEach((l) => l())
}

const subscribe = (cb: () => void) => {
  listeners.add(cb)
  return () => { listeners.delete(cb) }
}

export const useLastProject = (): string => useSyncExternalStore(subscribe, getLastProject)

// Fired by the Projects tab on the picker screen, where following the same link changes nothing: it opens the picker again.
export const CHOOSE_PROJECT_EVENT = 'loopboard:choose-project'

// The project a task or epic key belongs to: `DEMO-41` and `DEMO-E1` -> `DEMO` (a project key may hold a `-`).
export const projectOfKey = (key: string): string => {
  const i = key.lastIndexOf('-')
  return i > 0 ? key.slice(0, i) : ''
}

export const OPEN_COLUMNS = new Set(['todo', 'in_progress', 'review'])
const REST_ORDER = ['backlog', 'done', 'canceled']
export const COLUMN_WORDS: Record<string, string> = { backlog: 'Backlog', done: 'Done', canceled: 'Canceled' }

// The list's order: open epics, those that wait on him first (most asks first), then stalled ones, then the rest
// in the board's order; with "Show all", then backlog, done and canceled ones.
export function epicsInOrder(epics: ProjectEpic[], all: boolean): ProjectEpic[] {
  const open = epics.filter((e) => OPEN_COLUMNS.has(e.column))
  const rank = (e: ProjectEpic) => (e.on_you > 0 ? 0 : e.stalled ? 1 : 2)
  const sorted = open.map((e, i) => ({ e, i }))
    .sort((a, b) => rank(a.e) - rank(b.e) || b.e.on_you - a.e.on_you || a.i - b.i).map((x) => x.e)
  if (!all) return sorted
  const rest = REST_ORDER.flatMap((c) => epics.filter((e) => e.column === c))
  return [...sorted, ...rest]
}

// "3 of 10 done", or "no tasks yet".
export const progressWords = (p: { done: number; total: number }) =>
  p.total ? `${p.done} of ${p.total} done` : 'no tasks yet'
