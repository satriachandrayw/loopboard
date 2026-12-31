// The epic page in design F (GitHub issue #40): what its brief and its task list say, worked out from the epic read.
// Counts come from each task's derived status, never the stored one.
import { onYou } from './format'
import { sentToAgent } from './pendingSend'
import type { Decision, NeedsInputAsk, TaskView } from './types'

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
// One nobody has taken says Not started on its row, so the red line leaves it out too (loopboard#64).
export const stalledTasks = (tasks: EpicTask[]) => tasks.filter((t) => isOpen(t) && t.stalled && !t.parked && !t.not_started)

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

// Each open question once on the epic page (loopboard#57): under its task's row. A question task whose summary is the
// question shows it as its summary; any other open question about a listed task (its decisions, its stored question,
// a follow-up after its Merge) is a line under that row. A question no row shows (no task, a task in another epic or
// not listed) stays once elsewhere: an open decision in the Decisions panel, else in the brief's "needs your input"
// list. The brief's Next, its Last and the Activity name such a question by its task or code, without its text.
export interface QuestionLine { code: string | null; text: string; optional?: boolean }
export interface QuestionPlaces {
  lines: Map<string, QuestionLine[]> // under each row, by task key
  texts: Set<string> // every question text a row shows (as its summary or a line)
  codes: Set<string> // the decision codes whose question a row shows
  said: Set<string> // every open question the page shows (rows, Decisions panel, the brief's list): Next, Last and Activity leave it out
  brief: NeedsInputAsk[] | undefined // the brief's list: the questions neither a row nor the Decisions panel shows
  panel: Decision[] // the decisions the Decisions panel lists: all but the open ones a row shows
  moved: number // how many open decisions it leaves out for that
}

const LISTED = new Set<string>(['todo', 'in_progress', 'review'])
const norm = (s: string | null | undefined) => (s ?? '').trim()

export function questionPlaces(tasks: EpicTask[], asks: NeedsInputAsk[] | undefined, decisions: Decision[]): QuestionPlaces {
  const rows = tasks.filter((t) => LISTED.has(t.status) && !t.in_backlog)
  const open = decisions.filter((d) => d.status === 'open')
  const all = new Set([...open.map((d) => norm(d.question)), ...(asks ?? []).filter((a) => a.kind === 'question').map((a) => norm(a.text)),
    ...rows.flatMap((t) => (t.pending?.follow_ups ?? []).map((f) => norm(f.question)))].filter(Boolean))
  const texts = new Set<string>()
  // A question task's own summary first: that row is the question.
  for (const t of rows) if (all.has(norm(t.summary))) texts.add(norm(t.summary))
  const lines = new Map<string, QuestionLine[]>()
  const add = (key: string, code: string | null, text: string, optional?: boolean) => {
    const k = norm(text)
    if (!k || texts.has(k)) return
    texts.add(k)
    lines.set(key, [...(lines.get(key) ?? []), { code, text: k, ...(optional ? { optional } : {}) }])
  }
  // A question its agent asked after his Merge goes under that merge's row (design A), even when the decision names
  // another listed task: every row's follow-ups before any row's own decisions.
  for (const t of rows) for (const f of t.pending?.follow_ups ?? []) add(t.key, f.code, f.question)
  for (const t of rows) {
    for (const d of open) if (d.task_key === t.key) add(t.key, d.reply_code, d.question, d.optional)
    if (t.decision_ask) add(t.key, t.decision_ask.reply_code, t.decision_ask.question)
    for (const a of asks ?? []) if (a.kind === 'question' && a.task_key === t.key) add(t.key, null, a.text)
  }
  const codes = new Set([...[...lines.values()].flat().map((l) => l.code).filter((c): c is string => !!c),
    ...open.filter((d) => texts.has(norm(d.question))).map((d) => d.reply_code)])
  // A question no row shows stays in the Decisions panel when it is an open decision there, else in the brief's list.
  const panel = decisions.filter((d) => !(d.status === 'open' && codes.has(d.reply_code)))
  const inPanel = new Set(panel.filter((d) => d.status === 'open').map((d) => norm(d.question)))
  const brief = asks?.filter((a) => !(a.kind === 'question' && (texts.has(norm(a.text)) || inPanel.has(norm(a.text)))))
  const said = new Set([...texts, ...inPanel, ...(brief ?? []).filter((a) => a.kind !== 'pr').map((a) => norm(a.text))])
  return { lines, texts, codes, said, brief, panel, moved: decisions.length - panel.length }
}
