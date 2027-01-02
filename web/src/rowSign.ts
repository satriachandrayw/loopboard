// Where a task stands, as one sign (GitHub issue #37): the epic page's task rows and the tasks board's cards show
// the most urgent one that applies, in the words the board card and the task page already use. A task with nothing
// going on (a planned Todo, an In progress task no agent works on) shows none, so the signs stand out.
import { personName } from './activity'
import { agentMarker, markerWord, waitMarker, type Marker } from './brief'
import { ageSince, FLAG_TEXT, NOBODY_TOOK, NOT_STARTED, nowSeconds, onYou, OPEN_TASK } from './format'
import { asksAbout, pendingLine, sentToAgent } from './pendingSend'
import { NOTE_MAX_AGE } from './paperNote'
import { toolName } from './runnerQueueCopy'
import { CARRIED, FALLBACK } from './sourceWords'
import type { TaskView } from './types'
import { waitLabel, waitTail } from './waitLabel'

// Most urgent first. `confirm` is last: only a done task has it, and nothing else applies to one.
// `pending` (a review action in flight) goes before `you` while the task waits on him, else beside `note`.
export const SIGN_ORDER = ['pending', 'you', 'stalled', 'quiet', 'working', 'note', 'waiting', 'not_working', 'not_started', 'confirm'] as const
export type SignKind = (typeof SIGN_ORDER)[number]

export interface RowSign {
  kind: SignKind
  text: string
  // The look it borrows: a flag (On you amber, Stalled red, the confirm amber) or the agent marker's dot.
  look: 'flag-you' | 'flag-red' | 'marker'
  // The marker class (AgentMarker's: working, quiet, not-working, waiting) or the note's own.
  tone?: string
  title?: string
  lead?: string // the start of `text` that stands out: until when it waits
}

type SignTask = TaskView & { parked?: boolean }

const OPEN = new Set<string>([...OPEN_TASK, 'blocked'])

// The agent marker the row can know without the task's links (a board view carries `links_summary` only): the
// heartbeat state, else Running / Not running from its agent links, then a booked scheduled wait.
export function rowMarker(t: Pick<SignTask, 'agent_state' | 'links_summary' | 'last_activity_at' | 'wait'> & { status?: string }, now: number): Marker | null {
  let m = agentMarker([], t.agent_state, now)
  if (!m) {
    const agents = Object.values(t.links_summary ?? {}).filter((l) => l.agent)
    if (agents.length) {
      // links_summary's word for an agent link in progress (worker reads.link_state) is `running`
      const running = agents.some((l) => l.state === 'running' || l.states?.some((s) => s.state === 'running'))
      m = { state: running ? 'running' : 'not_running', agent: null, at: t.last_activity_at }
    }
  }
  return waitMarker(m, t.wait, now, t.status)
}

// The agent on the task, as a name: the heartbeat's agent, else the agent the task waits on.
function agentOf(t: SignTask, m: Marker | null): string | null {
  if (m?.agent) return personName(`agent:${m.agent}`)
  return t.waiting_on?.startsWith('agent:') ? personName(t.waiting_on) : null
}

// The agent a task row names beside its sign (the epic page, issue #40): the same agent the sign's words name.
export function rowAgent(t: SignTask, now = nowSeconds()): string | null {
  return agentOf(t, rowMarker(t, now))
}

const named = (word: string, agent: string | null) => (agent ? `${word} · ${agent}` : word)

export function rowSign(t: SignTask, now = nowSeconds()): RowSign | null {
  // Done by its agent, waiting for his Confirm done: the task reads Review (no link decides it) or Done. His turn,
  // in the confirm's own words rather than a bare On you.
  const confirm: RowSign = { kind: 'confirm', text: FLAG_TEXT.awaiting_confirmation, look: 'flag-you' }
  if (t.status === 'done' || t.status === 'canceled') {
    return t.status === 'done' && t.flags.includes('awaiting_confirmation') ? confirm : null
  }
  if (!OPEN.has(t.status)) return null
  // Nobody has taken it (loopboard#64): it says so below, never a red Stalled.
  const stalled = Boolean(t.stalled && !t.parked && !t.not_started)
  if (t.flags.includes('awaiting_confirmation') && onYou(t)) return confirm
  // A Merge, Close or Send back he sent that its agent has not acted on (loopboard#57): the row says it is with the
  // agent, in the task page's words, rather than On you; a question asked on the task after it is his again.
  const p = t.pending
  const sent: RowSign | null = p ? { kind: 'pending', text: pendingLine(p, now), look: 'marker',
    tone: p.state === 'queued' ? 'note-queued' : 'note-delivered' } : null
  if (sent && onYou(t) && sentToAgent(t)) return sent
  // Its agent asked him something about it since (loopboard#57 part 2, design A): his turn, named as that send's next
  // step; the row lists the question under it, and the question's own row folds into this one.
  if (p?.follow_ups?.length) {
    return { kind: 'you', text: `On you · ${asksAbout(p)}`, look: 'flag-you', title: p.follow_ups[0].question }
  }
  if (onYou(t)) {
    // A stalled task waiting on him keeps its one sign; the word says it is also why the epic is stalled.
    return { kind: 'you', text: stalled ? 'On you · stalled' : 'On you', look: 'flag-you', title: t.decision_ask?.question }
  }
  if (stalled) {
    const due = t.wait?.state === 'overdue' ? ` · ${waitTail(t.wait, now)}` : ''
    return { kind: 'stalled', text: `Stalled${due}`, look: 'flag-red', title: due ? waitLabel(t.wait!, now) : undefined }
  }
  const m = rowMarker(t, now)
  const agent = agentOf(t, m)
  if (m?.state === 'quiet') return { kind: 'quiet', text: named(markerWord(m, now), agent), look: 'marker', tone: 'quiet' }
  if (m?.state === 'working' || m?.state === 'running') {
    return { kind: 'working', text: named(markerWord(m, now), agent), look: 'marker', tone: 'working' }
  }
  if (sent) return sent
  // A note to Paperclip that was not sent is said for a day (the task page keeps why), so it does not stay forever.
  const n = t.note?.state === 'not_sent' && now - t.note.at > NOTE_MAX_AGE ? undefined : t.note
  if (n) {
    const runner = toolName(n.runner)
    if (n.state === 'not_sent') return { kind: 'note', text: 'Note not sent', look: 'flag-red', title: 'Open the task to see why' }
    if (n.state === 'queued' && n.runner === CARRIED && now - n.at > NOTE_MAX_AGE) {
      return { kind: 'note', text: 'Note waited over a day', look: 'marker', tone: 'note-queued', title: 'Open the task to see what became of it' }
    }
    if (n.state === 'queued') {
      // Its queue holds no record of this task, so the note went to the task itself (issue #77): no runner is named.
      const unlinked = n.runner === FALLBACK && !Object.values(t.links_summary ?? {}).some((l) => l.queue === FALLBACK)
      return { kind: 'note', text: unlinked ? 'Note queued' : `Queued for ${runner}`, look: 'marker', tone: 'note-queued', title: 'Nudge: waiting to be delivered' }
    }
    const age = ageSince(n.at, now)
    if (n.runner === CARRIED) {
      return { kind: 'note', text: `Sent to ${agent ?? runner}${age ? ` · ${age}` : ''}`, look: 'marker', tone: 'note-delivered',
        title: 'Note: posted in Paperclip, waiting for a reply' }
    }
    return { kind: 'note', text: `Delivered to ${agent ?? runner}${age ? ` · ${age}` : ''}`, look: 'marker', tone: 'note-delivered',
      title: `Nudge: delivered, waiting for ${agent ?? runner} to act` }
  }
  // Until when first, for the row cuts what it waits for to two lines; with nothing booked only its status says it waits.
  if (t.wait && (m?.state === 'waiting' || t.status === 'waiting')) {
    const tail = waitTail(t.wait, now)
    const lead = tail.charAt(0).toUpperCase() + tail.slice(1)
    return { kind: 'waiting', lead, text: `${lead} · ${t.wait.what}`, look: 'marker', tone: 'waiting', title: waitLabel(t.wait, now) }
  }
  if (m?.state === 'not_working' || m?.state === 'not_running') {
    return { kind: 'not_working', text: named(markerWord(m, now), agent), look: 'marker', tone: 'not-working' }
  }
  if (t.not_started) return { kind: 'not_started', text: NOT_STARTED, look: 'marker', tone: 'not-working', title: NOBODY_TOOK }
  return null
}

// The kinds a board card shows as its Next line: a message of his in flight. The others it says elsewhere (the needs
// you chip, the marker, the Stalled flag, the `Waiting:` line), so the card and the epic row agree without repeats.
export const CARD_SIGN = new Set<SignKind>(['pending', 'note'])
