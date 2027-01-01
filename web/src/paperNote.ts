// A note to a Paperclip issue (loopboard#72): what the box, the "Your note" panel and the activity say about it. The
// reasons are the Worker's (worker/src/loopboard/runner_queue.py HELD, NOT_SENT); a Worker test keeps the lists equal.
import { personName } from './activity'
import { fmtWib } from './format'
import { CARRIED } from './sourceWords'
import type { NoteRoute, RunnerMessage, TaskMessagesResponse } from './types'

// A note that waited longer is never sent.
export const NOTE_MAX_AGE = 24 * 3600

// Why a note still waits, and what happens next.
export const HELD: Record<string, string> = {
  paperclip_down: 'Paperclip is not answering. The note goes out once it does, within 24 hours of writing it.',
  login_refused: 'Paperclip refused the login that posts notes. The note waits until that is fixed, for at most 24 hours.',
  unsure: 'Paperclip did not confirm the note, so it may be there already. The next try looks for it first.',
  agent_retry: 'Paperclip is about to try the agent\u2019s last run again, and a comment now would set the issue to To do. The note goes out after that.',
}

// Why a note was not sent, and what he can do.
export const NOT_SENT: Record<string, string> = {
  agent_paused: 'The agent is paused in Paperclip. Resume it there, then press Nudge and send it again.',
  agent_off: 'The agent on this issue can\u2019t work any more. Assign another one in Paperclip, then press Nudge and send it again.',
  issue_paused: 'The issue is paused in Paperclip. Resume it there, then press Nudge and send it again.',
  issue_done: 'The issue was already done, and a note would reopen it.',
  issue_canceled: 'The issue was already canceled, and a note would reopen it.',
  not_on_board: 'The issue is no longer on this board.',
  review_format: 'It is written like a review, and that could approve the work. Press Nudge and say it in other words.',
  too_old: 'It waited more than 24 hours, so it may be out of date. If it still fits, press Nudge and send it again.',
  refused: 'Paperclip did not accept it. Write it on the issue instead.',
  issue_blocked: 'The issue is marked Blocked, and a comment would change it to To do. Change its status in Paperclip, then send it again.',
  card_waits: 'A question on the issue still waits for you, and a comment would withdraw it. Answer that first, then send it again.',
  no_agent: 'No agent has the issue, so nobody would answer. Assign one in Paperclip, then send it again.',
  switched_off: 'Messages to this company are switched off, so nothing was sent. Write it on the issue instead.',
}

// The same for an Ask to validate (loopboard#111), where the words of a note do not fit.
const CHECK_HELD: Record<string, string> = {
  paperclip_down: 'Paperclip is not answering. The request goes out once it does, within 24 hours of your tap.',
  login_refused: 'Paperclip refused the login that posts comments. The request waits until that is fixed, for at most 24 hours.',
  unsure: 'Paperclip did not confirm the request, so it may be there already. The next try looks for it first.',
  agent_retry: 'Paperclip is about to try the agent\u2019s last run again, and a comment now would set the issue to To do. The request goes out after that.',
}
const CHECK_NOT_SENT: Record<string, string> = {
  agent_paused: 'The agent is paused in Paperclip. Resume it there, then ask again.',
  agent_off: 'The agent on this issue can\u2019t work any more. Assign another one in Paperclip, then ask again.',
  issue_paused: 'The issue is paused in Paperclip. Resume it there, then ask again.',
  issue_done: 'The issue was already done, and a comment would reopen it.',
  issue_canceled: 'The issue was already canceled, and a comment would reopen it.',
  review_format: 'The done-when is written like a review, and that could approve the work. Change its words, then ask again.',
  too_old: 'It waited more than 24 hours. If you still want it checked, ask again.',
  refused: 'Paperclip did not accept it. Ask on the issue instead.',
  issue_blocked: 'The issue is marked Blocked, and a comment would change it to To do. Change its status in Paperclip, then ask again.',
  card_waits: 'A question on the issue still waits for you, and a comment would withdraw it. Answer that first, then ask again.',
  no_agent: 'No agent has the issue, so nobody would answer. Assign one in Paperclip, then ask again.',
  switched_off: 'Messages to this company are switched off, so nothing was sent. Ask on the issue instead.',
}

// The same in a few words, for the activity: the panel has the whole sentence.
const SHORT: Record<string, string> = {
  agent_paused: 'the agent is paused', agent_off: 'no working agent on the issue', issue_paused: 'the issue is paused', issue_done: 'the issue is done',
  issue_canceled: 'the issue is canceled', not_on_board: 'the issue left this board', review_format: 'written like a review',
  too_old: 'waited over 24 hours', refused: 'Paperclip did not accept it', issue_blocked: 'the issue is blocked',
  card_waits: 'a question waits on the issue', no_agent: 'no agent on the issue', switched_off: 'switched off for this company',
}
// Where opening the issue is what helps.
const AT_ISSUE = new Set(['agent_paused', 'agent_off', 'issue_paused', 'issue_done', 'issue_canceled', 'refused', 'issue_blocked', 'card_waits', 'no_agent', 'switched_off'])

export const PAPER = {
  title: 'Your note to Paperclip',
  state: { queued: 'Queued', delivered: 'Sent', acted: 'Replied', not_sent: 'Not sent' } as Record<RunnerMessage['state'], string>,
  queued: (ref: string) => `Waiting to go to ${ref} in Paperclip.`,
  sent: (ref: string, at: string) => `Sent to ${ref} at ${at}.`,
  replyShows: 'If the agent replies, it shows here.', // a source on the gateway may never send one
  open: 'Open it in Paperclip \u2197',
  waits: 'No reply yet. The agent\u2019s next comment there shows here.',
  replied: (who: string, at: string) => `${who} replied at ${at}`,
  starts: (agent: string, ref: string) => `Sending starts the agent ${agent} on ${ref} in Paperclip. Your note is posted there as a comment.`,
  startsNobody: (ref: string) => `Your note is posted on ${ref} in Paperclip as a comment. No agent is assigned there, so it starts nobody.`,
  wasPaused: (agent: string) => `${agent} was paused in Paperclip at the last try. A note goes out only once it is resumed there.`,
  closed: { issue_done: 'The Paperclip issue is done. A note would reopen it, so none is sent from here.',
    issue_canceled: 'The Paperclip issue is canceled. A note would reopen it, so none is sent from here.' } as Record<string, string>,
  // The panel's line under Nudge and Ask to validate: what a tap costs.
  asks: (agent: string, ref: string) => `Nudge sends ${agent} your note. Ask to validate asks ${agent} to check the finished work. Each starts one agent run on ${ref} in Paperclip.`,
  noAgent: (ref: string) => `No agent has ${ref} in Paperclip, so nobody would answer. Assign one there first.`,
  // An Ask to validate that still waits: a second one would start the agent again.
  checkQueued: (ref: string) => `Asked to validate. It is waiting to go to ${ref}.`,
  checkSent: (agent: string, until: string) => `Waiting for ${agent}. If no answer comes, you can ask again after ${until}.`,
  checkTitle: 'Your request to validate',
  checkText: (points: number) => points
    ? `You asked the agent to check ${points} ${points === 1 ? 'point' : 'points'} of this task and to show proof for each.`
    : 'You asked the agent to check what the issue asks for and to show proof for each part.',
  answered: 'Answered',
  checkWaits: 'No answer yet. It shows here when the agent has checked.',
}

// The box's line: what a send does, or, after a note found the agent paused, that it must be resumed first.
export const paperHint = (n: NoteRoute, last: RunnerMessage | null = null): string =>
  n.agent && last?.state === 'not_sent' && last.not_sent_reason === 'agent_paused' ? PAPER.wasPaused(personName(`agent:${n.agent}`))
    : n.agent ? PAPER.starts(personName(`agent:${n.agent}`), n.ref) : PAPER.startsNobody(n.ref)

// The task's newest note to Paperclip, and its newest Ask to validate there.
const newest = (q: Pick<TaskMessagesResponse, 'messages'> | null, kind: RunnerMessage['kind']): RunnerMessage | null =>
  (q?.messages ?? []).filter((m) => m.runner === CARRIED && !m.source && !m.about && m.kind === kind).reduce<RunnerMessage | null>(
    (a, m) => (!a || m.id > a.id ? m : a), null)
export const newestNote = (q: Pick<TaskMessagesResponse, 'messages'> | null): RunnerMessage | null => newest(q, 'comment')
// The panels under the actions, the newest first.
export const paperPanels = (q: Pick<TaskMessagesResponse, 'messages'> | null): RunnerMessage[] =>
  [newestNote(q), newest(q, 'validate')].filter((m): m is RunnerMessage => !!m).sort((a, b) => b.id - a.id)

// What he sent last to a source on the gateway, when it did not go or still waits for a reason: only then is there something to
// say that the activity does not show at a glance. An answer has a panel of its own.
export function sentWithFault(q: Pick<TaskMessagesResponse, 'messages'> | null): RunnerMessage | null {
  const last = (q?.messages ?? []).filter((m) => m.source && !m.about && m.kind !== 'answer').reduce<RunnerMessage | null>((a, m) => (!a || m.id > a.id ? m : a), null)
  return last && (last.state === 'not_sent' || (last.state === 'queued' && last.held_reason)) ? last : null
}

// Why a second Ask to validate would send nothing: one still waits to go, or was sent within the last day and has no answer.
export function checkWaits(q: Pick<TaskMessagesResponse, 'messages'>, note: NoteRoute, agent: string, now: number): string | null {
  const m = q.messages.find((x) => x.runner === CARRIED && x.kind === 'validate' && x.target === note.target
    && (x.state === 'queued' || (x.state === 'delivered' && now - (x.delivered_at ?? 0) < NOTE_MAX_AGE)))
  return !m ? null : m.state === 'queued' ? PAPER.checkQueued(note.ref) : PAPER.checkSent(agent, fmtWib((m.delivered_at ?? 0) + NOTE_MAX_AGE))
}
// What a request asked for, in one line.
export function checkText(m: Pick<RunnerMessage, 'task_criteria' | 'text'>): string {
  return [PAPER.checkText(m.task_criteria?.length ?? 0), m.text?.trim()].filter(Boolean).join(' ')
}
// The verdicts of an answer, counted by the points it numbers or lists: a check that failed must not read as one that passed
// because only its first line shows. Null when no line starts with a verdict.
export function verdicts(reply: string): { met: number; not: number; unsure: number } | null {
  const n = { met: 0, not: 0, unsure: 0 }
  for (const line of reply.split('\n')) {
    const v = /^\W*(?:\d+\W+)?(?:check\W+)?(not met|met|can(?:no|['\u2019]?)t tell)(?=\W*(?:[:.,;(|*\u2013\u2014-]|$))/i.exec(line)?.[1]?.toLowerCase()
    if (v) n[v === 'met' ? 'met' : v === 'not met' ? 'not' : 'unsure'] += 1
  }
  return n.met + n.not + n.unsure ? n : null
}
export function verdictLine(reply: string): string | null {
  const v = verdicts(reply)
  return v && [v.not ? `${v.not} not met` : '', v.unsure ? `${v.unsure} can\u2019t tell` : '', v.met ? `${v.met} met` : ''].filter(Boolean).join(', ')
}
// The agent's answer without the line that only names the request.
export const checkReply = (reply: string): string => reply.replace(/^[^\w\n]*validation\s*#?\s*\d+[^\w\n]*\n+/i, '')

const checked = (kind?: string) => kind === 'validate'
export const held = (reason: string | null | undefined, kind?: string): string | undefined => (checked(kind) ? CHECK_HELD : HELD)[reason ?? '']
export const notSent = (reason: string | null | undefined, kind?: string): string =>
  (checked(kind) ? CHECK_NOT_SENT[reason ?? ''] : undefined) ?? NOT_SENT[reason ?? ''] ?? 'It could not be sent.'
export const notSentShort = (reason: unknown): string | null => (typeof reason === 'string' ? SHORT[reason] ?? null : null)
export const helpsAtIssue = (reason: string | null | undefined): boolean => AT_ISSUE.has(reason ?? '')
export const issueRef = (target: string): string => target.replace(`${CARRIED}:`, '')
