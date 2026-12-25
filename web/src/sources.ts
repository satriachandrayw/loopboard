// Whether each source still tells the board what happens there (docs/contract.md): one read for the whole app, shared by
// the bar on the board, the mark on a task and the Sources page.
import { createContext, useContext } from 'react'
import { fmtWib } from './format'
import type { GatewaySource, LinkSummary, Source } from './types'

// Re-read while a page stays open: a source turns quiet by the clock, with no change to announce it.
export const SOURCES_REFRESH_MS = 60_000

export const SourcesContext = createContext<Source[]>([])
export const useSources = () => useContext(SourcesContext)

const NAMES: Record<string, string> = {
  orca: 'Orca', kanban: 'Kanban', github: 'GitHub pull requests', 'github-issues': 'GitHub issues', paperclip: 'Paperclip',
  'hermes-asks': 'Hermes asks', 'hermes-threads': 'Hermes threads', wiki: 'Wiki',
}
// A source with no name of its own here reads as it calls itself: `my-tracker` -> `My tracker`.
export const sourceName = (name: string): string =>
  NAMES[name] ?? name.charAt(0).toUpperCase() + name.slice(1).replace(/[-_]/g, ' ')

const WIB_DATE = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', year: 'numeric', month: 'numeric', day: 'numeric' })
const WIB_CLOCK = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', hour: '2-digit', minute: '2-digit', hour12: false })
const WIB_DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', day: 'numeric', month: 'short' })

// `04:00` today, `25 Dec 04:00` on another day.
export function sinceTime(at: number, now: number): string {
  const d = new Date(at * 1000)
  const clock = WIB_CLOCK.format(d)
  return WIB_DATE.format(d) === WIB_DATE.format(new Date(now * 1000)) ? clock : `${WIB_DAY.format(d)} ${clock}`
}
export const exactTime = fmtWib

const LATE = 300 // seconds a change may wait at the gateway before the page says so
export const late = (g: GatewaySource, now: number): boolean => g.waiting > 0 && g.waiting_since != null && now - g.waiting_since > LATE

// The ways to the Sources page show once a source has reported: until then the board is exactly as it was.
export const anyReported = (sources: Source[]): boolean => sources.some((s) => s.state !== 'unknown')

export const quietSources = (sources: Source[]): Source[] => sources.filter((s) => s.state === 'quiet')

const noGood = (s: Source, now: number) =>
  s.last_good_at == null ? 'no good update yet' : `no good update since ${sinceTime(s.last_good_at, now)}`

// `Orca: no good update since 04:00. Its tasks may be out of date.`
export function quietText(s: Source, now: number): string {
  return `${sourceName(s.name)}: ${noGood(s, now)}. ${s.name === 'wiki' ? 'Project notes' : 'Its tasks'} may be out of date.`
}

// `Orca`, `Orca and Kanban`, `Orca, Kanban and Wiki`.
export function nameList(sources: Source[]): string {
  const names = sources.map((s) => sourceName(s.name))
  return names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}

// The bar's lines: one per source for one or two, one line for more (the machine they all run on is probably off).
export function quietLines(quiet: Source[], now: number): string[] {
  if (quiet.length < 3) return quiet.map((s) => quietText(s, now))
  return [`${quiet.length} sources have no good update: ${nameList(quiet)}. Their tasks may be out of date.`]
}

const FINISHED = new Set(['done', 'live', 'canceled'])
const OPEN_TASK = new Set(['todo', 'in_progress', 'review', 'blocked'])

// The quiet sources an open task still depends on: those with a link that is not finished.
export function quietFor(task: { status: string; links_summary?: Record<string, LinkSummary> }, sources: Source[]): Source[] {
  if (!OPEN_TASK.has(task.status)) return []
  return quietSources(sources).filter((s) => {
    const l = task.links_summary?.[s.name]
    return !!l && (l.states ? l.states.some((x) => !FINISHED.has(x.state)) : !FINISHED.has(l.state))
  })
}
