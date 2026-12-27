// A note to a Paperclip issue (loopboard#72): what the box, the "Your note" panel and the activity say about it. The
// reasons are the Worker's (worker/src/loopboard/runner_queue.py HELD, NOT_SENT); a Worker test keeps the lists equal.
import { personName } from './activity'
import { CARRIED } from './sourceWords'
import type { NoteRoute, RunnerMessage, TaskMessagesResponse } from './types'

// A note that waited longer is never sent.
export const NOTE_MAX_AGE = 24 * 3600

// Why a note still waits, and what happens next.
export const HELD: Record<string, string> = {
  paperclip_down: 'Paperclip is not answering. The note goes out once it does, within 24 hours of writing it.',
  login_refused: 'Paperclip refused the login that posts notes. The note waits until that is fixed, for at most 24 hours.',
  unsure: 'Paperclip did not confirm the note, so it may be there already. The next try looks for it first.',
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
}

// The same in a few words, for the activity: the panel has the whole sentence.
const SHORT: Record<string, string> = {
  agent_paused: 'the agent is paused', agent_off: 'no working agent on the issue', issue_paused: 'the issue is paused', issue_done: 'the issue is done',
  issue_canceled: 'the issue is canceled', not_on_board: 'the issue left this board', review_format: 'written like a review',
  too_old: 'waited over 24 hours', refused: 'Paperclip did not accept it',
}
// Where opening the issue is what helps.
const AT_ISSUE = new Set(['agent_paused', 'agent_off', 'issue_paused', 'issue_done', 'issue_canceled', 'refused'])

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
  onlyNotes: 'Paperclip takes only a note from here.',
}

// The box's line: what a send does, or, after a note found the agent paused, that it must be resumed first.
export const paperHint = (n: NoteRoute, last: RunnerMessage | null = null): string =>
  n.agent && last?.state === 'not_sent' && last.not_sent_reason === 'agent_paused' ? PAPER.wasPaused(personName(`agent:${n.agent}`))
    : n.agent ? PAPER.starts(personName(`agent:${n.agent}`), n.ref) : PAPER.startsNobody(n.ref)

// The task's newest note to Paperclip.
export const newestNote = (q: Pick<TaskMessagesResponse, 'messages'> | null): RunnerMessage | null =>
  (q?.messages ?? []).filter((m) => m.runner === CARRIED && m.kind === 'comment').reduce<RunnerMessage | null>(
    (a, m) => (!a || m.id > a.id ? m : a), null)

export const notSent = (reason: string | null | undefined): string => NOT_SENT[reason ?? ''] ?? 'It could not be sent.'
export const notSentShort = (reason: unknown): string | null => (typeof reason === 'string' ? SHORT[reason] ?? null : null)
export const helpsAtIssue = (reason: string | null | undefined): boolean => AT_ISSUE.has(reason ?? '')
export const issueRef = (target: string): string => target.replace(`${CARRIED}:`, '')
