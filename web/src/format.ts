import { detailHref } from './readableLink'
import { toTaskItself } from './runnerQueueCopy'
import { CARRIED, linkWords } from './sourceWords'
import type { LinkSummary } from './types'

const OPEN = new Set(['backlog', 'todo', 'in_progress', 'blocked', 'review'])

// Ages as the mockups show them: now, 25m, 26h, 3d.
export function formatAge(seconds: number): string {
  const s = Math.max(0, seconds)
  if (s < 60) return 'now'
  if (s < 3600) return `${Math.floor(s / 60)}m`
  if (s < 48 * 3600) return `${Math.floor(s / 3600)}h`
  return `${Math.floor(s / 86400)}d`
}

// How long a Backlog epic or task has been parked: whole days, or `parked <1 d`.
export function parkedText(sinceSeconds: number, now = nowSeconds()): string {
  const days = Math.floor((now - sinceSeconds) / 86400)
  return days < 1 ? 'parked <1 d' : `parked ${days} d`
}

// Unfiled items active within this window are listed by default and counted in the Inbox.
export const UNFILED_WINDOW = 14 * 86400

export const nowSeconds = () => Math.floor(Date.now() / 1000)

export const ageSince = (since: number | null | undefined, now = nowSeconds()) =>
  since == null ? null : formatAge(now - since)

// `human:jo` -> you, `agent:builder` -> builder, `source:CI` -> CI.
export function who(waitingOn: string | null | undefined): string | null {
  if (!waitingOn) return null
  if (waitingOn.startsWith('human:')) return 'you'
  const i = waitingOn.indexOf(':')
  return i >= 0 ? waitingOn.slice(i + 1) : waitingOn
}

// `owner` -> `OW`, `jo.doe` -> `JD`. Shared by the task and epic board cards.
export function initials(owner: string): string {
  const parts = owner.trim().split(/[\s._-]+/).filter(Boolean)
  // By code point, so an initial outside the BMP is not split in half.
  const first = (s: string) => Array.from(s)[0]
  const letters = parts.length > 1 ? first(parts[0]) + first(parts[1]) : Array.from(owner.trim()).slice(0, 2).join('')
  return letters.toUpperCase()
}

export function waitKind(waitingOn: string | null | undefined): 'human' | 'agent' | 'source' | null {
  if (waitingOn?.startsWith('human:')) return 'human'
  if (waitingOn?.startsWith('agent:')) return 'agent'
  if (waitingOn?.startsWith('source:')) return 'source'
  return null
}

// "Waiting on you" on a task: it has a question of its own on Needs you (`waits_on_you`, quiet board). A server
// without the field falls back to the stored waiter.
export function onYou(t: { waiting_on: string | null; waits_on_you?: boolean }): boolean {
  return t.waits_on_you ?? waitKind(t.waiting_on) === 'human'
}

// Nobody has taken it (loopboard#64), in the words every page uses.
export const NOT_STARTED = 'Not started'
export const NOBODY_TOOK = 'nobody has taken it'

// What a task card says instead of "you" when it waits on the owner with no question of its own.
export const quietWait = (flags: string[]) => (flags.includes('merged_not_live') ? 'waiting for the release' : 'nothing to answer')

// An unfiled item is open unless done (or merged and live) or canceled.
export function isOpenItem(r: { category?: string; status_category?: string; live_at?: number | null }): boolean {
  const cat = r.category ?? r.status_category ?? 'todo'
  return OPEN.has(cat) && !r.live_at
}

// Tell the header to re-count its badges after a write.
export const REFRESH_EVENT = 'loopboard:refresh'
export const announceChange = () => window.dispatchEvent(new Event(REFRESH_EVENT))

export const FLAG_TEXT: Record<string, string> = {
  awaiting_approval: 'awaiting your approval',
  awaiting_confirmation: 'awaiting your confirmation',
  // Waiting on his input (issue #35): his turn, not stuck. The Worker drops `blocked` when this is the only block.
  blocked_needs_input: 'needs you',
  blocked: 'blocked',
  merged_not_live: 'merged, not live',
}
// Blocked is red; the rest are neutral (amber is reserved for the On you tag).
export const RED_FLAGS = new Set(['blocked'])

// With the title at hand, the link carries its words (readableLink.ts).
export const epicHref = (key: string, title?: string | null) => detailHref('epic', key, title)

export const REVIEW_LIMIT = 3

export const COLUMN_RULES: Record<string, string> = {
  backlog: 'Parked ideas. Nothing starts here.',
  todo: 'You said go. Spec and plan get written and approved.',
  in_progress: 'Agents building. Moves by itself.',
  review: 'Handed over to review, merge and deploy.',
  done: 'Live, not just merged. Hides after 7 days.',
}

export const taskHref = (key: string, title?: string | null) => detailHref('task', key, title)

// A task's open statuses as the Worker works them out (derive.OPEN_STATUSES; worker/tests/test_waiting_status.py keeps the two
// the same). Every list of open tasks uses this one. The epics board has no Waiting, so its lists name their own columns.
export const OPEN_TASK = ['todo', 'in_progress', 'waiting', 'review'] as const

export const TASK_COLUMNS: [string, string][] = [
  ['todo', 'Todo'], ['in_progress', 'In progress'], ['waiting', 'Waiting'], ['review', 'Review'], ['done', 'Done'],
]
// Where a task can be moved by hand: never to Waiting, which only its work can say (loopboard#134).
export const MOVE_COLUMNS = TASK_COLUMNS.filter(([c]) => c !== 'waiting')

// `🗂 1 card done · ⑂ 2 PRs merged`; other sources by name. A source whose links are in more than one state
// (`states`, open first) leads with what is still open (#7): `◎ 11 Orca links: 1 waiting · 10 done`.
// A source with an open link comes before a source whose links are all finished; each group keeps its order.
// A blocked link that waits on the owner comes as `needs_you` in `states` and reads "needs you"; a source with one
// leads the whole line, as the one thing on the card that is his turn.
const FINISHED = new Set(['merged', 'live', 'done', 'canceled'])
const lead = (s: LinkSummary) => s.states?.[0]?.state ?? s.state
const rank = (s: LinkSummary) => (lead(s) === 'needs_you' ? 0 : FINISHED.has(lead(s)) ? 2 : 1)
const word = (state: string) => (state === 'needs_you' ? 'needs you' : state)

export function linksText(summary: Record<string, LinkSummary>): string {
  return Object.entries(summary)
    .map((e, n) => [e, n] as const)
    .sort(([[, a], i], [[, b], j]) => rank(a) - rank(b) || i - j)
    .map(([[key, { count, state, states, source, kind }]]) => {
      const what = linkWords(source ?? key, kind, count)
      if (states && states.length > 1) return `${what}: ${states.map((s) => `${s.count} ${word(s.state)}`).join(' · ')}`
      return `${what} ${word(states?.length === 1 ? states[0].state : state)}`
    })
    .join(' · ')
}

export const STATUS_TEXT: Record<string, string> = {
  todo: 'Todo', in_progress: 'In progress', waiting: 'Waiting', review: 'Review', done: 'Done', canceled: 'Canceled',
}

// One chip per source: `🗂 1 card done`, `⑂ 2 PRs merged`.
export function linkChips(summary: Record<string, LinkSummary>): string[] {
  return Object.entries(summary).map(([src, s]) => linksText({ [src]: s }))
}

const WIB = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Jakarta', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false,
})

// `9 Dec 2026, 14:05 WIB`: Asia/Jakarta time for a unix-seconds stamp.
export const fmtWib = (seconds: number): string => `${WIB.format(new Date(seconds * 1000))} WIB`

const str = (v: unknown): string | null => (typeof v === 'string' && v ? v : null)

const QUEUED_WORDS: Record<string, string> = {
  send_back: 'Sent back', revise: 'Asked for revision', cancel: 'Asked to cancel', merge: 'Asked to merge', close: 'Asked to close',
  validate: 'Asked to validate',
}
const RUNNER_NAME: Record<string, string> = { hermes: 'Hermes', orca: 'Orca', paperclip: 'Paperclip' }

// Human wording for an activity event kind (`task.status_changed` -> `Moved to Review`).
export function activityText(kind: string, payload?: Record<string, unknown> | null): string {
  const p = payload ?? {}
  switch (kind) {
    case 'task.created': return 'Task created'
    case 'task.status_changed': {
      const to = str(p.to)
      const moved = to ? `Moved to ${STATUS_TEXT[to] ?? to.replaceAll('_', ' ')}` : 'Status changed'
      const reason = str(p.reason) // set when its decision moved the task (`Decision D-12 answered`)
      return reason ? `${moved}: ${reason}` : moved
    }
    case 'task.done_confirmed': return 'Confirmed done'
    case 'task.updated': return 'Task updated'
    case 'task.merged': return str(p.into) ? `Merged into ${p.into}` : 'Task merged'
    case 'item.linked': return 'Linked work'
    case 'item.unlinked': return 'Unlinked work'
    case 'item.filed': return 'Filed work'
    case 'item.updated': return 'Linked work updated'
    case 'item.deployed': return 'Deployed'
    case 'decision.linked': return 'Decision linked'
    case 'decision.created': return 'Decision asked'
    case 'decision.answered': return 'Decision answered'
    case 'task.message_queued': {
      const sent = QUEUED_WORDS[str(p.kind) ?? ''] ?? 'Sent to the agent'
      const runner = str(p.runner) ?? str(p.source) // a source on the gateway carries its own
      if (runner === CARRIED && p.kind === 'comment') return 'Note to Paperclip'
      if (runner === CARRIED && p.kind === 'answer') return 'Answer queued for Paperclip'
      if (toTaskItself(p.target)) return sent // no runner holds the task: none is named (issue #77)
      return runner ? `${sent} (${RUNNER_NAME[runner] ?? runner})` : sent
    }
    case 'task.message_delivered': return str(p.link) && !str(p.source) ? 'Sent to Paperclip' : 'Delivered to the agent'
    case 'task.message_not_sent': return 'Not sent'
    case 'task.message_waits': return 'Still waits'
    case 'task.message_acted': return str(p.reply) ? 'Agent replied' : 'Agent acted on it'
    default: {
      const w = kind.replace('.', ' ').replaceAll('_', ' ')
      return w.charAt(0).toUpperCase() + w.slice(1)
    }
  }
}

// A task with no epic: nobody has said why yet, or it was said to fit none, which is no gap in the filing format.
export const noEpicText = (t: { no_epic?: boolean }) => (t.no_epic ? 'Fits no epic' : 'No epic')
