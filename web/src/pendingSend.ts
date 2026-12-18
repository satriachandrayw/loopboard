// A review action in flight (loopboard#57): once he presses Merge, Close or Send back, the request is with the agent
// until it acts. The task page reads it from the queue it already loads, the epic page's rows from the task view's
// `pending` (the Worker's PENDING_SQL); both say it in the same words, and the same action is not offered again.
import { QUEUE } from './runnerQueueCopy'
import type { NeedsInputAsk, RunnerMessage, TaskPending } from './types'

export const PENDING_KINDS = ['merge', 'close', 'send_back'] as const
export type PendingKind = (typeof PENDING_KINDS)[number]

const isPending = (k: string): k is PendingKind => (PENDING_KINDS as readonly string[]).includes(k)

// The newest not-acted Merge, Close and Send back of a queue (newest first, one per kind), as the row's `pending`.
export function pendingSends(messages: RunnerMessage[]): TaskPending[] {
  const out: TaskPending[] = []
  const newest = [...messages].sort((a, b) => b.created_at - a.created_at || b.id - a.id)
  for (const m of newest) {
    if (m.state === 'acted' || !isPending(m.kind) || out.some((p) => p.kind === m.kind)) continue
    out.push({ kind: m.kind, state: m.state, runner: m.runner, at: m.created_at, pr: m.pr })
  }
  return out
}

const DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', year: 'numeric', month: 'numeric', day: 'numeric' })
const HM = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', hour: '2-digit', minute: '2-digit', hour12: false })
const DM = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', day: 'numeric', month: 'short' })

// When he sent it, in WIB: `at 18:51` today, `on 17 Dec at 18:51` on another day.
export function sentWhen(at: number, now: number): string {
  const d = new Date(at * 1000)
  const hm = `at ${HM.format(d)}`
  return DAY.format(d) === DAY.format(new Date(now * 1000)) ? hm : `on ${DM.format(d)} ${hm}`
}

const SENT: Record<PendingKind, string> = { merge: 'Merge sent to', close: 'Close sent to', send_back: 'Sent back to' }
const WORD: Record<PendingKind, string> = { merge: 'Merge', close: 'Close', send_back: 'Send back' }
// A pull request's tag on the task page while his action on it is with the agent, in place of "Your review".
export const SENT_TAG: Record<PendingKind, string> = { merge: 'Merge sent', close: 'Close sent', send_back: 'Sent back' }

// A row's Merge, Close or Send back is still with its agent and nothing was asked on the task since: the review it
// answered is not his turn any more. A question asked after it (a follow-up) is.
export const sentToAgent = (t: { pending?: TaskPending; decision_ask?: { asked_at: number } }): boolean =>
  !!t.pending && (t.decision_ask?.asked_at ?? 0) <= t.pending.at

// A task's "needs your input" (its asks and the `blocked_needs_input` flag) past a review already sent: the "PR #n
// waiting for your review" ask goes, as on the epic page and the board's epic card; with nothing left, so does the
// flag. A question asked in words stays.
export function pastSentReview<T extends { pending?: TaskPending; flags: string[]; needs_input?: NeedsInputAsk[] }>(t: T):
  { flags: string[]; needs_input: NeedsInputAsk[] | undefined } {
  if (!t.pending || !t.needs_input) return { flags: t.flags, needs_input: t.needs_input }
  const keep = t.needs_input.filter((a) => a.kind !== 'pr')
  return { needs_input: keep, flags: keep.length ? t.flags : t.flags.filter((f) => f !== 'blocked_needs_input') }
}

export const runnerName = (runner: string) => QUEUE.runner[runner] ?? runner

export interface FollowUp { reply_code: string; question: string; asked_at: number }

// The decision asked on the task after the send (the agent's follow-up question), else null.
export const followUpOf = (p: TaskPending, asked: FollowUp | null | undefined): FollowUp | null =>
  asked && asked.asked_at > p.at ? asked : null

// The one line (the disabled action's reason, the epic row's sign): `Merge sent to Hermes at 18:51 · waiting for its
// answer`; still queued, it says the runner has not picked it up; with a question asked on the task since, it names
// that question's code instead (`· Hermes asked you D-12 at 18:53`).
export function pendingLine(p: TaskPending, now: number, asked: FollowUp | null = null): string {
  const who = runnerName(p.runner)
  const wait = asked ? `${who} asked you ${asked.reply_code} ${sentWhen(asked.asked_at, now)}`
    : p.state === 'queued' ? `waiting for ${who} to pick it up` : 'waiting for its answer'
  return `${SENT[p.kind]} ${who} ${sentWhen(p.at, now)} · ${wait}`
}

// The brief's Next while it is in flight: the runner's pill, then this.
export function pendingNext(p: TaskPending, now: number): string {
  const verb = p.state === 'queued' ? 'picks up' : 'answers'
  return `${verb} your ${WORD[p.kind]}, sent ${sentWhen(p.at, now)}`
}
