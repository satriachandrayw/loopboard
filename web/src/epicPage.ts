// The epic page in design F (GitHub issue #40): what its brief and its task list say, worked out from the epic read.
// Counts come from each task's derived status, never the stored one.
import { onYou } from './format'
import { sentToAgent } from './pendingSend'
import type { TaskView } from './types'

export type EpicTask = TaskView & { parked?: boolean; no_progress_since?: number }

// The task list's groups, in the board's column order; done folds behind its count.
export const GROUPS = ['todo', 'in_progress', 'review', 'done'] as const
export type Group = (typeof GROUPS)[number]
export const GROUP_WORD: Record<Group, string> = { todo: 'Todo', in_progress: 'In progress', review: 'Review', done: 'Done' }
export const COLUMN_WORD: Record<string, string> = {
  backlog: 'Backlog', todo: 'Todo', in_progress: 'In progress', review: 'Review', done: 'Done', canceled: 'Canceled',
}
const OPEN = new Set<string>(['todo', 'in_progress', 'review'])
// A line that names tasks names at most this many, then says how many more.
export const KEYS_SHOWN = 8

const isOpen = (t: EpicTask) => OPEN.has(t.status)

// `DEMO-168` -> `168`: the epic's own tasks share its project, so a line names them by number.
export const shortKey = (key: string) => key.slice(key.lastIndexOf('-') + 1)

export function statusCounts(tasks: EpicTask[]): Record<Group, number> {
  const out: Record<Group, number> = { todo: 0, in_progress: 0, review: 0, done: 0 }
  for (const t of tasks) if (t.status in out) out[t.status as Group] += 1
  return out
}

// Open tasks with a question of their own for him (the amber "On you"), and open tasks that are stalled. A task whose
// Merge, Close or Send back is still with its agent (loopboard#57) is not his turn: its row says so instead.
export const waitingOnYou = (tasks: EpicTask[]) => tasks.filter((t) => isOpen(t) && onYou(t) && !sentToAgent(t))
export const stalledTasks = (tasks: EpicTask[]) => tasks.filter((t) => isOpen(t) && t.stalled && !t.parked)

// Open tasks with no real progress for the status page's forgotten window (the read's `no_progress_since`), and the
// newest of their last moves: none of them has moved since then. A stalled task is left out: the stalled line names
// it, and a key sits in one red line only. Null when there are none.
export function noProgress(tasks: EpicTask[]): { since: number; tasks: EpicTask[] } | null {
  const stalled = new Set(stalledTasks(tasks).map((t) => t.key))
  const quiet = tasks.filter((t) => isOpen(t) && typeof t.no_progress_since === 'number' && !stalled.has(t.key))
  if (!quiet.length) return null
  return { since: Math.max(...quiet.map((t) => t.no_progress_since!)), tasks: quiet }
}

// Tasks an agent marked done that wait for him to confirm them: what puts `awaiting_confirmation` on the epic.
export const awaitingConfirm = (tasks: EpicTask[]) =>
  tasks.filter((t) => t.status === 'review' && t.flags.includes('awaiting_confirmation'))

// The line above Confirm done, in the task page's voice ("The agent says this is done. Is it?"), before the keys.
export const confirmWords = (n: number) =>
  n === 1 ? ['The agent says task ', ' is done. Is it?'] : ['The agents say tasks ', ' are done. Are they?']

// The button under that line: it says how many tasks it confirms when there are several.
export const confirmButtonWords = (n: number) => (n > 1 ? `Confirm ${n} tasks done` : 'Confirm done')

// After a confirm, the tasks that could not be confirmed (the others did).
export const confirmFailedWords = (keys: string[]) =>
  `Could not confirm ${keys.length === 1 ? 'task' : 'tasks'} ${keys.map(shortKey).join(', ')}. Try again on ${keys.length === 1 ? 'its' : 'their'} own page.`

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

export const waitsWords = (n: number) => (n ? `${plural(n, 'task waits', 'tasks wait')} on you` : 'Nothing waits on you')
export const stalledWords = (n: number) => (n ? `${plural(n, 'task is', 'tasks are')} stalled` : 'no task is stalled')
export const noProgressWords = (n: number, since: string) => `${plural(n, 'task', 'tasks')} with no progress since ${since}`

const WIB_DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', year: 'numeric', month: 'numeric', day: 'numeric' })
const WIB_HM = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', hour: '2-digit', minute: '2-digit', hour12: false })
const WIB_DM = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', day: 'numeric', month: 'short' })

// `22 Nov` in WIB.
export const dayWords = (at: number) => WIB_DM.format(new Date(at * 1000))

// `15:30` today, `15 Dec, 15:30` on another day (WIB): when the epic stalled.
export function dayTime(at: number, now: number): string {
  const d = new Date(at * 1000)
  const hm = WIB_HM.format(d)
  return WIB_DAY.format(d) === WIB_DAY.format(new Date(now * 1000)) ? hm : `${WIB_DM.format(d)}, ${hm}`
}
