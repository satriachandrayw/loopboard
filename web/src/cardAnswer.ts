// His answer to a question card, given on the board (loopboard#73): what the form, the "Your answer" panel and the
// activity say. The reasons are the Worker's (worker/src/loopboard/runner_queue.py HELD, HELD_ANSWER, NOT_SENT,
// NOT_SENT_ANSWER); a Worker test keeps the lists equal.
import { PAPERCLIP } from './paperNote'
import type { ActivityRow, CardForm, Decision, RunnerMessage, TaskMessagesResponse } from './types'

// Why an answer still waits, and what happens next.
export const ANSWER_HELD: Record<string, string> = {
  paperclip_down: 'Paperclip is not answering. Your answer waits here and goes out once it does. After 24 hours it is marked Not sent and the question opens again.',
  login_refused: 'Paperclip refused the login that sends answers. Your answer waits until that is fixed. After 24 hours it is marked Not sent and the question opens again.',
  unsure: 'Paperclip has not confirmed your answer, so it may be there already. The next try reads the card first.',
  agent_busy: 'The agent is still saving its work, and Paperclip takes no answer until that is done. It goes out after that.',
}

// Why an answer was not sent, and what he can do.
export const ANSWER_NOT_SENT: Record<string, string> = {
  agent_paused: 'The agent is paused in Paperclip. Resume the agent there, then answer again.',
  agent_off: 'The agent can\u2019t work any more. Assign another one in Paperclip, then answer again.',
  issue_paused: 'The issue is paused in Paperclip. Resume the issue there, then answer again.',
  issue_done: 'The issue was already done, so the question is closed.',
  issue_canceled: 'The issue was already canceled, so the question is closed.',
  not_on_board: 'The issue is no longer on this board.',
  too_old: 'It waited more than 24 hours, so it may be out of date. If it still fits, answer again.',
  refused: 'Paperclip did not accept it. Answer it in Paperclip instead.',
  card_answered: 'Paperclip already had an answer to this question, so yours was not used.',
  card_gone: 'The agent took the question back or replaced it. You don\u2019t need to do anything.',
  card_changed: 'The agent changed the question after you read it. Read the new one, then answer again.',
}

// The same in a few words, for the activity.
const SHORT: Record<string, string> = {
  agent_paused: 'the agent is paused', agent_off: 'no working agent', issue_paused: 'the issue is paused', issue_done: 'the issue is done',
  issue_canceled: 'the issue is canceled', not_on_board: 'the issue left this board', too_old: 'waited over 24 hours',
  refused: 'Paperclip did not accept it', card_answered: 'already answered in Paperclip', card_gone: 'the question was taken back',
  card_changed: 'the question changed',
}

// Not sent because the question is over: nothing went wrong and nothing is left to do.
export const isOver = (reason: string | null | undefined): boolean => ['card_answered', 'card_gone', 'issue_done', 'issue_canceled'].includes(reason ?? '')
export const answerNotSent = (reason: unknown): string => ANSWER_NOT_SENT[String(reason)] ?? 'It could not be sent.'
export const answerNotSentShort = (reason: unknown): string | null => SHORT[String(reason)] ?? null

export const CARD = {
  title: 'Your answer to Paperclip',
  formLabel: 'Answer this question',
  pick: 'Pick one',
  several: 'pick one or more',
  optional: 'optional',
  why: 'Why',
  own: 'Something else',
  ownLabel: 'Your own answer',
  send: 'Send answer',
  sending: 'Sending\u2026',
  // Accepting records his choice and no more.
  only: 'Your answer only tells the agent your choice. It does not merge, publish or change anything by itself.',
  see: 'Open it in Paperclip \u2197',
  // Why Send is off, beside it.
  pickFirst: 'Pick an answer first',
  whyFirst: 'Say why first',
  restFirst: 'Answer the rest first',
  cut: 'The text here is shortened. Read all of it in Paperclip before you answer.',
  queued: (answer: string, ref: string) => `Queued for ${ref}: ${answer}`,
  changed: 'The question changed while you were here. Read it again, then answer.',
  back: (answer: string, at: string) => `Your answer \u201c${answer}\u201d (${at}) was not sent.`,
  rowBack: (reason: string) => `Your answer was not sent${SHORT[reason] ? `: ${SHORT[reason]}` : ''}.`,
  goes: (ref: string) => `Goes to ${ref} in Paperclip next, usually within a minute or two.`,
  notUsed: 'Not used',
  range: (min: number, max: number, n: number) => min === max ? `Pick ${min}` : max < n ? `Pick ${min || 'up'} to ${max}` : min ? `Pick at least ${min}` : 'Pick any',
  there: (answer: string) => `The answer there: \u201c${answer}\u201d.`,
}

// One question's state in the form.
export interface Given { options: string[]; own: boolean; text: string }
export const EMPTY: Given = { options: [], own: false, text: '' }
export const TYPED_MAX = 1000

export interface CardAnswerBody {
  action: 'accept' | 'reject' | 'respond'
  options?: string[]
  reason?: string
  answers?: { question: string; options: string[]; text?: string }[]
}

// The request for what he filled in, or null while it is not complete. The Worker checks the same rules again.
export function answerBody(form: CardForm, side: 'accept' | 'reject' | null, ticked: string[], reason: string,
  given: Record<string, Given>): CardAnswerBody | null {
  if (form.type === 'confirm') {
    if (side === 'reject') {
      const why = reason.trim()
      if (why.length > TYPED_MAX || (form.reason === 'required' && !why)) return null
      return form.reason !== 'no' && why ? { action: 'reject', reason: why } : { action: 'reject' }
    }
    if (side !== 'accept') return null
    if (!form.options?.length) return { action: 'accept' }
    if (ticked.length < (form.min ?? 0) || ticked.length > (form.max ?? form.options.length)) return null
    return { action: 'accept', options: ticked }
  }
  const answers: NonNullable<CardAnswerBody['answers']> = []
  for (const q of form.questions ?? []) {
    const g = given[q.id] ?? EMPTY
    const text = q.mode === 'text' || g.own ? g.text.trim() : ''
    if (text.length > TYPED_MAX || (g.own && q.mode !== 'text' && !text)) return null
    if (!g.options.length && !text) {
      if (q.required) return null
      continue
    }
    answers.push({ question: q.id, options: g.options, ...(text ? { text } : {}) })
  }
  return answers.length ? { action: 'respond', answers } : null
}

const isCardAnswer = (m: Pick<RunnerMessage, 'runner' | 'kind'>) => m.runner === PAPERCLIP && m.kind === 'answer'
export const isCardAnswerRow = (row: ActivityRow): boolean =>
  row.type === 'event' && row.message?.kind === 'answer' && row.message.runner === PAPERCLIP

// The answers the task page shows a panel for, oldest first: every one still on its way, and the newest. One that was
// not sent while its question is open again is left out: the question's own card says so, above the buttons.
export function shownAnswers(q: Pick<TaskMessagesResponse, 'messages'> | null, open: Set<string | null>): RunnerMessage[] {
  const all = (q?.messages ?? []).filter(isCardAnswer).sort((a, b) => a.id - b.id)
  return all.filter((m, i) => (m.state === 'queued' || i === all.length - 1) && !(m.state === 'not_sent' && open.has(m.decision_code)))
}

export const askedBy = (decisions: Decision[] | undefined, code: string | null): Decision | null =>
  decisions?.find((d) => d.reply_code === code) ?? null
