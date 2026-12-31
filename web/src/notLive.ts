// The words of the Not live page (GitHub issue #119), worked out from GET /api/not-live only.
import type { NotLiveProject, NotLivePull, NotLiveRepo } from './types'

const pulls = (n: number) => `${n} pull ${n === 1 ? 'request' : 'requests'}`

const STATE: Record<NotLivePull['state'], string> = {
  merged: '', draft: 'Draft', checks: 'Checks running', ready: 'Ready to merge', on_hold: 'On hold', needs_work: 'Needs work', unread: 'Open',
}
const NEED: Record<string, string> = { conflict: 'Conflict', checks_failed: 'Checks failed', changes_requested: 'Changes requested', agent: 'With its agent' }
export type Tone = 'ready' | 'work' | 'plain'

export function tag(p: NotLivePull): { word: string; tone: Tone } | null {
  if (p.state === 'merged') return null
  if (p.state === 'needs_work') return { word: NEED[p.need ?? ''] ?? STATE.needs_work, tone: 'work' }
  return { word: STATE[p.state], tone: p.state === 'ready' ? 'ready' : 'plain' }
}

const WHY: Record<string, string> = {
  back_merge: 'Live branch merged back', docs: 'Docs only', tests: 'Tests only', docs_tests: 'Docs and tests only',
}
export const why = (w: string | undefined): string | null => (w ? WHY[w] ?? null : null)

// `today`, `1 day`, `24 days`: how long something waits, in whole days.
export function days(at: number, now: number): string {
  const n = Math.floor(Math.max(0, now - at) / 86400)
  return n < 1 ? 'today' : `${n} ${n === 1 ? 'day' : 'days'}`
}

// Nearest to a merge first, then what somebody has to fix; what nobody expects to move comes last.
const ORDER: NotLivePull['state'][] = ['ready', 'needs_work', 'checks', 'unread', 'draft', 'on_hold', 'merged']
export const byStage = (rows: NotLivePull[]): NotLivePull[] =>
  [...rows].sort((a, b) => ORDER.indexOf(a.state) - ORDER.indexOf(b.state) || a.at - b.at)

export const isLost = (p: NotLivePull) => p.why === 'elsewhere'
export const nothing = (p: NotLiveProject) => !p.waiting && !p.open && !p.apart && !p.elsewhere
export const waitsText = (n: number) => `${pulls(n)} merged, ${n === 1 ? 'waits' : 'wait'} for a release`
export const repoName = (r: Pick<NotLiveRepo, 'repo'>) => r.repo.split('/').pop() ?? r.repo

// The line under a project's numbers: only what is there.
export function restText(p: NotLiveProject): string {
  return [
    p.in_release > 0 && `${p.in_release} in an open release`,
    p.elsewhere > 0 && `${p.elsewhere} not on development`,
    p.apart > 0 && `${p.apart} counted apart`,
  ].filter(Boolean).join(' · ')
}
