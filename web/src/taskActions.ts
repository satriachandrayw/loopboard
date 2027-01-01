// The task page's actions (loopboard#55, design A3): which actions a task offers, in which order, and why one is
// disabled. components/TaskActions.tsx renders the plan: the first two as the row's main and second button, then
// More, which opens the rest in place with Cancel task apart at its right end.
import { sourceLine } from './bump'
import { nowSeconds } from './format'
import { nudgeClosed, nudgeShown } from './nudge'
import { shortTime } from './brief'
import { asksAbout, followUpOf, pendingLine, pendingSends } from './pendingSend'
import { checkWaits, newestNote, PAPER } from './paperNote'
import { queueKinds } from './runnerQueue'
import { ACTIONS, NOBODY, NUDGE, QUEUE } from './runnerQueueCopy'
import { CARRIED, sourceName } from './sourceWords'
import type { Decision, TaskDetailResponse, TaskMessagesResponse, TaskPending, TaskReview } from './types'

export type FollowUpDecision = Decision & { ask_task: string | null }

export type ActionId = 'nudge' | 'validate' | 'send_back' | 'revise' | 'merge' | 'close' | 'confirm' | 'confirm_linked'
  | 'move' | 'cancel'

export interface Action {
  id: ActionId
  label: string
  // Why it cannot be used now, in plain words; absent when it can.
  why?: string
  // A link that goes with the reason (where to act instead), and where the work stands at its source.
  link?: { href: string; label: string }
  source?: string | null
}

export interface ActionPlan {
  heading: string
  you: boolean // the task waits on him: the amber panel, the review or Confirm done first
  row: Action[] // the main action and the second one
  more: Action[] // the rest, in order, under More
  cancel: Action | null // apart at the right end of More
  tellsOnCancel: boolean // Cancel task tells the agent first (a cancel this session may send, none sent yet)
  review: TaskReview | null
  note: string | null // in place of a main button, on a task nobody has started: what it needs now, and why nothing can be validated (loopboard#129)
  lead: boolean // the row's first action is the page's filled button; not while a question waits above work nobody started
  hint: string | null
  moreHint: string | null // what the actions under More cost, said once they are open (loopboard#111)
  // The newest Merge, Close or Send back its agent has not acted on yet (loopboard#57): the task waits on the agent,
  // so the panel no longer asks the review; null with none.
  pending: TaskPending | null
  // The questions its agent asked after it (loopboard#57 part 2, design A), oldest first: the panel asks them, their
  // options as its buttons, and the sent action leaves the row. Empty with none.
  follow: FollowUpDecision[]
}

const CLOSED = new Set(['done', 'canceled'])
// The command behind each action (docs/contract.md, Commands); the others only change this task.
const COMMAND: Partial<Record<ActionId, string>> = {
  nudge: 'note', validate: 'validate', send_back: 'send_back', revise: 'revise', merge: 'merge', close: 'close',
}

// Work of a gateway source: an action its source did not say it takes is not there at all. What another source on the task can
// take (`kinds`, a pull request's review) stays.
function declaredOnly(list: Action[], q: TaskMessagesResponse, kinds: string[]): Action[] {
  return list.filter((a) => !COMMAND[a.id] || kinds.includes(a.id) || q.declared!.includes(COMMAND[a.id]!))
}

// A linked task in To do none of whose links has started (loopboard#129); one with a finished link beside an open one has.
const unstarted = (t: TaskDetailResponse): boolean => {
  const links = Object.values(t.links_summary ?? {})
  return t.status === 'todo' && links.length > 0 && links.every((l) => l.state === 'todo' && !l.states)
}

// An open question the page asks him in words: not one he may leave, nor one that waits for other work.
const asksHim = (t: TaskDetailResponse): boolean =>
  (t.open_asks?.length ? t.open_asks : t.ask && t.ask.ask_kind !== 'release' ? [t.ask] : [])
    .some((a) => !!a.question && !a.optional && !a.waits_for)

// Why the nudge cannot go, for a box the old page showed disabled (a task tracked only, an agent no runner reaches,
// one that names no agent): the same words, and the same link to its source.
function closedNudge(q: TaskMessagesResponse, agent: string): Pick<Action, 'why' | 'link' | 'source'> {
  if (q.note?.closed) {
    return { why: PAPER.closed[q.note.closed], link: q.note.url ? { href: q.note.url, label: PAPER.open } : undefined }
  }
  const noAgent = q.no_runner === 'no_agent'
  const source = noAgent ? null : sourceLine(q)
  if (source === null && !noAgent) {
    // The bump box off: the old refusal for a task tracked only, and where to answer it.
    return { why: QUEUE.refused.tracked_only, link: q.source_url ? { href: q.source_url, label: QUEUE.answerAt } : undefined }
  }
  const why = noAgent ? NUDGE.noAgent : q.no_runner === 'unknown' ? NUDGE.unknown(agent)
    : q.no_runner === CARRIED || q.agent ? NUDGE.tracked(agent, sourceName(q.source ?? CARRIED)) : QUEUE.refused.tracked_only
  const label = q.no_runner === 'unknown' || noAgent ? null : q.no_runner || q.agent ? NUDGE.atSource : QUEUE.answerAt
  return { why, link: label && q.source_url ? { href: q.source_url, label } : undefined, source }
}

export function taskActions({ task: t, q, nudgeOn, bumpOn, agent, hasAgent, hint, now = nowSeconds() }: {
  task: TaskDetailResponse
  q: TaskMessagesResponse | null // the queue read, when the task has one (queueShown)
  nudgeOn: boolean
  bumpOn: boolean
  agent: string // who the nudge reaches (nudgeAgent), `the agent` when nobody is named
  hasAgent: boolean // the task names an agent (its links' marker, or it waits on one)
  hint: string | null // the nudge's hint line (nudgeHint)
  now?: number
}): ActionPlan | null {
  if (t.status === 'canceled') return null
  const closed = CLOSED.has(t.status)
  const awaiting = t.flags.includes('awaiting_confirmation')
  const linked = Object.keys(t.links_summary ?? {}).length > 0
  const canSend = !!q?.can_send
  const kinds = q && canSend ? queueKinds(q) : []
  const review = q && canSend ? q.review : null
  // A task nobody has taken (loopboard#64) can still be started from here: an agent finds who has it, or starts it.
  const agentTask = !closed && (!!t.waiting_on?.startsWith('agent:') || !!t.not_started)
  const named = agent !== NOBODY

  // The nudge: shown on the old page while the switch is on, for a task an agent owns (or one waiting for his
  // Confirm done with the bump box on); disabled with why when nothing carries a note.
  const shown = nudgeShown(nudgeOn, q) && (agentTask || (awaiting && bumpOn) || !!q.note || !(q.unlinked || q.no_runner))
  const nudge: Action = { id: 'nudge', label: ACTIONS.label.nudge }
  if (shown && nudgeClosed(q)) Object.assign(nudge, closedNudge(q, agent))
  else if (!shown) {
    nudge.why = q && !canSend ? QUEUE.forbidden : closed ? (hasAgent ? ACTIONS.closed : ACTIONS.noAgent)
      : q?.runner && !nudgeOn ? NUDGE.off : q?.tracked_only ? QUEUE.refused.tracked_only
      : hasAgent ? NUDGE.unknown(agent) : ACTIONS.noAgent
    // A task tracked only (the switches off): where to answer it, as the old actions panel linked it.
    if (nudge.why === QUEUE.refused.tracked_only && q?.source_url) nudge.link = { href: q.source_url, label: QUEUE.answerAt }
  }

  // Ask to validate: one tap, once at a time. When nothing carries a note at all, its reason is the nudge's.
  const validate: Action = { id: 'validate', label: ACTIONS.label.validate }
  // Work in Paperclip that takes a note takes this too (loopboard#111): its own agent is asked, on the issue.
  const there = shown && q.note && !q.note.closed ? q.note : null
  if (there?.agent) {
    const waits = checkWaits(q!, there, agent, now)
    if (waits) validate.why = waits
  } else if (!kinds.includes('validate') && shown && nudgeClosed(q)) {
    Object.assign(validate, { why: nudge.why, link: nudge.link, source: nudge.source })
  } else if (kinds.includes('validate')) {
    if (q!.messages.some((m) => m.kind === 'validate' && m.state === 'queued')) validate.why = ACTIONS.validateQueued(agent)
  } else if (there) {
    validate.why = PAPER.noAgent(there.ref)
  } else {
    validate.why = q && !canSend ? QUEUE.forbidden : q?.unlinked ? ACTIONS.unlinked
      : q?.tracked_only ? QUEUE.refused.tracked_only : !hasAgent ? ACTIONS.noAgent : closed ? ACTIONS.closed
      : NUDGE.unknown(agent)
  }

  // Linked work nobody has started (loopboard#129): Confirm done is never in the row. With no agent on it either, the
  // panel says so in place of disabled buttons, and the question above, when there is one, stays the one thing to do.
  const fresh = unstarted(t)
  const asked0 = fresh && asksHim(t)
  const nobody = !!t.not_started || (!hasAgent && !t.owner?.startsWith('agent:'))
  const untaken = fresh && nobody && !!validate.why && validate.why !== QUEUE.forbidden && (asked0 || nudge.why === ACTIONS.noAgent)
  const note = untaken ? ACTIONS.untaken(asked0) : null
  if (note) Object.assign(validate, { why: note, link: undefined, source: undefined })

  // The status, as the Details sheet offered it: his Confirm done when the task waits for it, a linked open task's
  // Confirm done (asks once more), and Move on a task no link moves.
  const status: Action[] = [
    ...(awaiting ? [{ id: 'confirm' as const, label: ACTIONS.label.confirm }]
      : linked && !closed ? [{ id: 'confirm_linked' as const, label: ACTIONS.label.confirm_linked }] : []),
    ...(!linked ? [{ id: 'move' as const, label: ACTIONS.label.move }] : []),
  ]
  // A Merge, Close or Send back already with the agent (loopboard#57) is not offered again until the agent acts: the
  // button stays, disabled, its reason saying when it went and that the answer is awaited.
  const sent = q && canSend ? pendingSends(q.messages) : []
  const own = (id: ActionId): Action => {
    const p = sent.find((s) => s.kind === id)
    return { id, label: ACTIONS.label[id], ...(p ? { why: pendingLine(p, now, followUpOf(p, t.decision_ask)) } : {}) }
  }
  // With the nudge switched off, Send back and Ask for revision keep their own buttons, as before.
  const ownNotes = (skip: string[]): Action[] => nudgeOn ? []
    : (['send_back', 'revise'] as const).filter((k) => kinds.includes(k) && !skip.includes(k)).map(own)

  let list: Action[]
  if (review) {
    list = [own('merge'), own('send_back'), own('close'), nudge, validate, ...ownNotes(['send_back']), ...status]
  } else if (awaiting) {
    list = [status[0], nudge, validate, ...ownNotes([]), ...status.slice(1)]
  } else if (shown || q?.runner || fresh) {
    list = [nudge, validate, ...ownNotes([]), ...status]
  } else {
    list = [...status, nudge, validate]
  }
  if (q?.declared) list = declaredOnly(list, q, kinds)
  // A review action in flight puts the review with the agent: the panel stops asking it (no amber, no question).
  // A question its agent asked after it (the Worker's link rule) is his again: the panel asks that instead.
  const sent0 = review ? sent[0] ?? null : null
  const ups = sent0 && t.pending?.kind === sent0.kind ? t.pending.follow_ups ?? [] : []
  const pending = sent0 && ups.length ? { ...sent0, follow_ups: ups } : sent0
  const follow = (t.follow_ups ?? []).filter((d) => d.status === 'open' && ups.some((f) => f.code === d.reply_code))
  if (follow.length) list = list.filter((a) => a.id !== pending!.kind)
  const asks = (!!review && (!pending || follow.length > 0)) || awaiting
  // What a tap costs there, under both buttons; a note that found the agent paused says that first.
  const cost = there?.agent && !(newestNote(q)?.not_sent_reason === 'agent_paused') ? PAPER.asks(agent, there.ref) : null
  // Under a question the panel asks, one action stays in the row (design A): the rest are under More.
  const row = list.filter((a) => !(fresh && a.id === 'confirm_linked') && !(untaken && a.why)).slice(0, follow.length ? 1 : 2)
  const asked = follow[0]?.asked_at ?? ups[0]?.asked_at
  return {
    heading: follow.length ? ACTIONS.followUp(asksAbout(pending!), follow.map((d) => d.reply_code), asked ? shortTime(asked, now) : '')
      : asks ? ACTIONS.waiting : (q?.declared && !q.runner && !kinds.length) || (untaken && !row.length) ? ACTIONS.own : ACTIONS.heading(agent),
    you: asks,
    pending,
    follow,
    note,
    lead: !follow.length && !asked0,
    row,
    more: list.filter((a) => !row.includes(a)),
    cancel: { id: 'cancel', label: ACTIONS.label.cancel },
    // A cancel already on its way (queued or delivered, not yet acted on) is not sent twice.
    tellsOnCancel: kinds.includes('cancel') && !q!.messages.some((m) => m.kind === 'cancel' && m.state !== 'acted'),
    review,
    hint: review ? QUEUE.reviewGoesTo(review, named ? agent : undefined)
      : shown && !nudgeClosed(q) ? cost ?? hint : null,
    moreHint: review ? cost : null,
  }
}

// The reasons to show under a set of visible actions: each distinct reason once, in order.
export function reasonsOf(actions: Action[]): Action[] {
  const seen = new Set<string>()
  return actions.filter((a) => a.why && !seen.has(a.why) && (seen.add(a.why), true))
}
