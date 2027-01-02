// A board card's three facts and a Needs you row's strip (docs/design-task-page-f.md, The board card and The Needs you
// row), worked out from the task view only: the PR bar, who holds the next step, and the newest change. Every rule is
// pure, and the next step follows the task page's own order (brief.ts nextOf), so the two never disagree.
import { personName } from './activity'
import { canReply } from './decisionCopy'
import { beatWords, nextOf, PR_TONES, type Marker, type PrBar } from './brief'
import { ageSince, onYou, parkedText } from './format'
import { pastSentReview, sentToAgent } from './pendingSend'
import { rowMarker } from './rowSign'
import { answerIn, CARRIED } from './sourceWords'
import type { DecisionAsk, LinkSummary, PrCounts, TaskLink, TaskView } from './types'

type CardTask = TaskView & { parked?: boolean }

// One segment per pull request in the bar's order, and `6/8 live`; null without any. `sent`: his Merge, Close or Send
// back is with the agent (loopboard#57), so a pull request that waited on him reads neutral, as on the task page.
export function prBarFromCounts(counts: PrCounts | null | undefined, sent = false): PrBar | null {
  if (!counts) return null
  const c = sent ? { ...counts, you: 0, draft: counts.draft + counts.you } : counts
  const segments = PR_TONES.flatMap((t) => Array<typeof t>(c[t] ?? 0).fill(t))
  return segments.length ? { segments, label: `${c.live}/${segments.length} live` } : null
}

// What the PRs row says with no bar.
export const noPrs = (links: Record<string, LinkSummary> | undefined) => (Object.values(links ?? {}).some((l) => l.kind === 'request') ? 'issue only' : 'no PRs')

// `you`: his turn (amber). `quiet`: nobody has to do anything now, or nothing he can answer (muted).
export interface CardNext { who: string | null; text: string; tone: 'you' | 'agent' | 'quiet'; title?: string }

// What the task asks him, in one line; the whole question is the tooltip.
function askNext(t: CardTask): CardNext {
  const you = (text: string, title?: string): CardNext => ({ who: 'You', text, tone: 'you', title })
  const follow = t.pending?.follow_ups ?? []
  const d: DecisionAsk | undefined = follow.length ? { asked_at: 0, reply_code: follow[0].code, question: follow[0].question, open: follow.length } : t.decision_ask
  if (d) {
    const more = d.open > 1 ? ` (+${d.open - 1} more)` : ''
    const source = d.reply_code.startsWith('pc:') ? CARRIED : d.source
    if (!canReply(d.reply_code)) return you(`${answerIn(source)}${more}: ${d.question}`, d.question)
    return you(`answer ${d.reply_code}${more}: ${d.question}`, `${d.reply_code}: ${d.question}`)
  }
  if (t.flags.includes('awaiting_confirmation')) return you('confirm it is done')
  const ask = pastSentReview(t).needs_input?.[0]
  if (ask?.kind === 'pr') return you(`review ${/^PR #\d+/.exec(ask.text)?.[0] ?? 'the PR'}`, ask.text)
  // A question's own task is titled with it: its title already says it.
  if (ask && ask.text.trim() !== t.summary.trim()) return you(ask.text, ask.text)
  return you('answer its question')
}

// The card's links as nextOf reads them: a board view carries only each source's states (reads.links_summary).
const CATEGORY: Record<string, string> = { running: 'in_progress', open: 'review', merged: 'review', live: 'done', needs_you: 'blocked' }
const asLinks = (t: CardTask): TaskLink[] => Object.values(t.links_summary ?? {}).flatMap((l) => (l.states ?? [l]).map(({ state }) => ({
  kind: l.kind, agent: l.agent, category: CATEGORY[state] ?? state, merged_at: state === 'merged' ? 1 : null, last_activity_at: 0 }) as TaskLink))

// Who has the next step and what it is. The card draws a scheduled wait and a send or note in flight itself.
export function cardNext(t: CardTask, now: number): CardNext {
  const quiet = (text: string, who: string | null = null): CardNext => ({ who, text, tone: 'quiet' })
  if (onYou(t) && !sentToAgent(t) && (t.status !== 'done' || t.flags.includes('awaiting_confirmation'))) return askNext(t)
  if (t.status === 'done') return quiet('Nothing left to do')
  if (t.parked) return quiet(t.waiting_since == null ? 'parked' : parkedText(t.waiting_since, now))
  const marker = rowMarker(t, now)
  // nextOf reads the running link's own words from the links; a board view carries them as `next_hint`.
  const running = marker?.state === 'working' || marker?.state === 'quiet' || marker?.state === 'running'
  const run = { agent: true, category: 'in_progress', next_step: t.next_hint ?? null, last_activity_at: 0 } as TaskLink
  const next = nextOf({ ask: null, status: t.status, flags: t.flags, waiting_on: t.waiting_on, not_started: t.not_started, pr_need: t.pr_need, waits_for: t.waits_for, optional: t.optional }, running || t.next_hint ? [run] : asLinks(t))
  if (next.who === 'agent') return { who: personName(t.waiting_on), text: beatWords(marker, next, now)?.next ?? next.text, tone: 'agent' }
  if (next.who === 'source') return quiet(next.text)
  if (next.who === 'owner') return quiet(next.text)
  return quiet(next.text ? `${next.name}: ${next.text}` : next.name)
}

// The newest change with its age: the link that moved last, else the task's own last edit.
export function cardLast(t: TaskView, now: number): { age: string; text: string } {
  const c = t.last_change
  return { age: ageSince(c?.at ?? t.last_activity_at, now) ?? '', text: c?.text ?? 'task updated' }
}

// The marker on a card or a strip: none on a finished task, where nobody is expected to work.
export const cardMarker = (t: Parameters<typeof rowMarker>[0] & { status?: string }, now: number): Marker | null =>
  t.status === 'done' || t.status === 'canceled' ? null : rowMarker(t, now)
