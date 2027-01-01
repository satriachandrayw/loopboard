// His answer to a question card, given on the board (loopboard#73): what the form, the "Your answer" panel and the
// activity say. The reasons are the Worker's (worker/src/loopboard/runner_queue.py HELD, HELD_ANSWER, NOT_SENT,
// NOT_SENT_ANSWER); a Worker test keeps the lists equal.
import { ANSWER, canReply } from './decisionCopy'
import { CARRIED, siteName } from './sourceWords'
import type { ActivityRow, CardForm, CardOption, CardQuestion, Decision, RunnerMessage, TaskMessagesResponse } from './types'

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
  issue_blocked: 'The issue is marked blocked, but no open issue blocks it, so an answer from here could set it to To do. Answer it in Paperclip instead.',
  switched_off: 'Answers to this company are switched off, so nothing was sent. Answer it in Paperclip instead.',
  card_answered: 'Paperclip already had an answer to this question, so yours was not used.',
  card_gone: 'The agent took the question back or replaced it. You don\u2019t need to do anything.',
  card_changed: 'The agent changed the question after you read it. Read the new one, then answer again.',
}

// The same in a few words, for the activity.
const SHORT: Record<string, string> = {
  agent_paused: 'the agent is paused', agent_off: 'no working agent', issue_paused: 'the issue is paused', issue_done: 'the issue is done',
  issue_canceled: 'the issue is canceled', not_on_board: 'the issue left this board', too_old: 'waited over 24 hours',
  refused: 'Paperclip did not accept it', issue_blocked: 'the issue is blocked', switched_off: 'switched off for this company', card_answered: 'already answered in Paperclip', card_gone: 'the question was taken back',
  card_changed: 'the question changed',
}

// Not sent because the question is over: nothing went wrong and nothing is left to do.
const OVER = ['card_answered', 'card_gone', 'issue_done', 'issue_canceled', 'already_answered', 'question_gone', 'record_done', 'record_canceled', 'record_not_found']
export const isOver = (reason: string | null | undefined): boolean => OVER.includes(reason ?? '')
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
  rowBackAt: (why: string | null) => `Your answer was not sent${why ? `: ${why}` : ''}.`,
  goes: (ref: string) => `Goes to ${ref} in Paperclip next, usually within a minute or two.`,
  notUsed: 'Not used',
  range: (min: number, max: number, n: number) => min === max ? `Pick ${min}` : max < n ? `Pick ${min || 'up'} to ${max}` : min ? `Pick at least ${min}` : 'Pick any',
  there: (answer: string) => `The answer there: \u201c${answer}\u201d.`,
}

// The same for a source on the gateway, by its name. The reasons are the contract's (docs/contract.md, Reporting); a Worker
// test keeps the lists equal. For a word that is not in it, the connector's own line says why.
const HELD_AT: Record<string, (place: string) => string> = {
  source_down: (p) => `${p} is not answering. Your answer waits and goes out once it does. After 24 hours it is marked Not sent and the question opens again.`,
  login_refused: (p) => `${p} refused the login that sends answers. Your answer waits until that is fixed. After 24 hours it is marked Not sent and the question opens again.`,
  agent_busy: (p) => `The agent is busy, and ${p} takes no answer until it is done. It goes out after that.`,
  unsure: (p) => `${p} has not confirmed your answer, so it may be there already. Look there before you answer it another way.`,
}
const NOT_SENT_AT: Record<string, [short: string, long: (place: string) => string]> = {
  agent_paused: ['the agent is paused', (p) => `The agent is paused in ${p}. Resume the agent there, then answer again.`],
  agent_off: ['no working agent', (p) => `The agent can\u2019t work any more. Assign another one in ${p}, then answer again.`],
  record_paused: ['the work is paused', (p) => `The work is paused in ${p}. Resume it there, then answer again.`],
  record_done: ['the work is done', () => 'The work was already done, so the question is closed.'],
  record_canceled: ['the work is canceled', () => 'The work was already canceled, so the question is closed.'],
  record_not_found: ['the question is not there any more', (p) => `The question is not in ${p} any more, so it is closed.`],
  already_answered: ['already answered there', (p) => `${p} already had an answer to this question, so yours was not used.`],
  question_gone: ['the question was taken back', () => 'The agent took the question back or replaced it. You don\u2019t need to do anything.'],
  question_changed: ['the question changed', () => 'The question changed after you read it. Read the new one, then answer again.'],
  text_not_allowed: ['the text is not allowed', (p) => `${p} does not allow this text. Say it in other words, then answer again.`],
  too_old: ['waited over 24 hours', () => 'It waited more than 24 hours, so it may be out of date. If it still fits, answer again.'],
  unknown_command: ['it takes no answers from here', (p) => `${p} can\u2019t take answers from here. Answer it in ${p} instead.`],
  refused: ['it was not accepted', (p) => `${p} did not accept it. Answer it in ${p} instead.`],
}

export interface PlaceWords {
  title: string; see: string; cut: string; queued: string; sent: string; own: string
  goes: (ref: string) => string
  held: (reason: string | null | undefined) => string | undefined
  notSent: (reason: unknown, evidence?: string | null) => string
  short: (reason: unknown) => string | null
}
const CARRIED_WORDS: PlaceWords = {
  title: CARD.title, see: CARD.see, cut: CARD.cut, queued: 'Answer queued for Paperclip', sent: 'Answer sent to Paperclip', own: CARD.own,
  goes: CARD.goes, held: (r) => ANSWER_HELD[r ?? ''], notSent: (r) => answerNotSent(r), short: answerNotSentShort,
}
// The contract's reasons in the words of today's script, which knew them first.
const TODAY: Record<string, string> = {
  source_down: 'paperclip_down', record_paused: 'issue_paused', record_done: 'issue_done', record_canceled: 'issue_canceled',
  already_answered: 'card_answered', question_gone: 'card_gone', question_changed: 'card_changed',
}
export const todayReason = (r: unknown): string => TODAY[String(r)] ?? String(r)
// What an answer goes to, by name: the issue the question is on, else its source.
export const goesTo = (source: string | null | undefined, ref: string | null | undefined): string =>
  !source || (source === CARRIED && ref) ? ref ?? siteName(CARRIED) : siteName(source)

// The words of an answer to a source on the gateway; without one, today's. A source that had its own words keeps them.
export function placeWords(source?: string | null): PlaceWords {
  if (!source) return CARRIED_WORDS
  const w = byName(source)
  return source !== CARRIED ? w : { ...CARRIED_WORDS,
    held: (r) => ANSWER_HELD[todayReason(r)] ?? w.held(r),
    notSent: (r, evidence) => ANSWER_NOT_SENT[todayReason(r)] ?? w.notSent(r, evidence),
    short: (r) => SHORT[todayReason(r)] ?? w.short(r) }
}
function byName(source: string): PlaceWords {
  const p = siteName(source)
  const known = (r: unknown) => (Object.hasOwn(NOT_SENT_AT, String(r)) ? NOT_SENT_AT[String(r)] : undefined)
  return {
    title: `Your answer to ${p}`, see: `Open it in ${p} \u2197`, cut: `The text here is shortened. Read all of it in ${p} before you answer.`,
    queued: `Answer queued for ${p}`, sent: `Answer sent to ${p}`, own: ANSWER.other,
    goes: () => `Goes to ${p} the next time it asks for answers.`,
    held: (r) => (r ? HELD_AT[r]?.(p) ?? `It still waits to go to ${p}.` : undefined),
    notSent: (r, evidence) => known(r)?.[1](p) ?? (evidence ? `${p} says: ${evidence}` : 'It could not be sent.'),
    short: (r) => known(r)?.[0] ?? null,
  }
}
// The same for a message he sent from a task (a nudge, Send back, Ask to validate and so on) to a source on the gateway.
const MESSAGE_HELD: Record<string, (place: string) => string> = {
  source_down: (p) => `${p} is not answering. Your message waits and goes out once it does, within 24 hours.`,
  login_refused: (p) => `${p} refused the login that brings messages. Yours waits until that is fixed, for at most 24 hours.`,
  agent_busy: () => 'The agent is busy. Your message goes out after that.',
  unsure: (p) => `${p} has not confirmed your message, so it may be there already. The next run looks for it first and never sends it twice.`,
}
const MESSAGE_NOT_SENT: Record<string, [short: string, long: (place: string) => string]> = {
  agent_paused: ['the agent is paused', (p) => `The agent is paused in ${p}. Resume it there, then send it again.`],
  agent_off: ['no working agent', (p) => `The agent can\u2019t work any more. Give the work to another one in ${p}, then send it again.`],
  record_paused: ['the work is paused', (p) => `The work is paused in ${p}. Resume it there, then send it again.`],
  record_done: ['the work is done', () => 'The work was already done, so nothing was sent.'],
  record_canceled: ['the work is canceled', () => 'The work was already canceled, so nothing was sent.'],
  record_not_found: ['the work is not there any more', (p) => `The work is not in ${p} any more.`],
  text_not_allowed: ['the text is not allowed', (p) => `${p} does not allow this text. Say it in other words.`],
  too_old: ['waited over 24 hours', () => 'It waited more than 24 hours, so it may be out of date. If it still fits, send it again.'],
  unknown_command: ['it does not take this', (p) => `${p} can\u2019t take this from here.`],
  refused: ['it was not accepted', (p) => `${p} did not accept it.`],
}
// Whether the same words may go through on another try: not when the work itself is over, or its source can't take them.
export const sendsAgain = (reason: unknown): boolean =>
  !['record_done', 'record_canceled', 'record_not_found', 'text_not_allowed', 'unknown_command'].includes(String(reason))
export function messageWords(source: string): Pick<PlaceWords, 'held' | 'short'> & { notSent: (reason: unknown, evidence?: string | null) => string } {
  const p = siteName(source)
  const known = (r: unknown) => (Object.hasOwn(MESSAGE_NOT_SENT, String(r)) ? MESSAGE_NOT_SENT[String(r)] : undefined)
  return {
    held: (r) => (r ? MESSAGE_HELD[r]?.(p) ?? `It still waits to go to ${p}.` : undefined),
    notSent: (r, evidence) => known(r)?.[1](p) ?? (evidence ? `${p} says: ${evidence}` : 'It could not be sent.'),
    short: (r) => known(r)?.[0] ?? null,
  }
}
// Why nothing was sent although he pressed Send; his choice stays in the form.
export const GIVE = {
  noAnswer: 'Loopboard can\u2019t reach the service that sends answers, so it may not be saved. Your choice is kept here: send it again in a minute.',
  switchedOff: (source: string) => `${siteName(source)} is switched off in Loopboard, so nothing was sent. Your choice is kept here.`,
  notTaken: (source: string) => `${siteName(source)} takes no answers from here now, so nothing was sent. Answer it there.`,
}
export function giveFailed(status: number, error: unknown, source: string | undefined): string | null {
  if (!source) return null
  if (status === 503) return GIVE.noAnswer
  if (status !== 409) return null
  return error === 'switched_off' ? GIVE.switchedOff(source) : error === 'not_accepted' || error === 'unknown_source' || error === 'wrong_format' ? GIVE.notTaken(source) : null
}

// One question with one answer, whose words the card's own line already says: it is asked with the plain form, as a question
// with choices always was. Only for a source on the gateway, and a question he can also answer by its code; every other form
// has its own fields (components/CardAnswer.tsx).
export function plainQuestion(d: Decision | null | undefined): CardQuestion | null {
  const f = d?.card_form
  if (!d?.answer_at?.gateway || !canReply(d.reply_code) || !f || f.type !== 'questions' || f.cut || f.questions?.length !== 1) return null
  const [q] = f.questions
  return q.mode !== 'multi' && !q.note && q.prompt.trim() === d.question.trim() ? q : null
}
export const optionLine = (o: CardOption): string => (o.note ? `${o.label}: ${o.note}` : o.label)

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

const isCardAnswer = (m: Pick<RunnerMessage, 'runner' | 'kind' | 'source'>) => (m.runner === CARRIED || !!m.source) && m.kind === 'answer'
export const isCardAnswerRow = (row: ActivityRow): boolean =>
  row.type === 'event' && row.message?.kind === 'answer' && (row.message.runner === CARRIED || !!row.message.source)

// The answers the task page shows a panel for, oldest first: every one still on its way, and the newest. One that was
// not sent while its question is open again is left out: the question's own card says so, above the buttons.
export function shownAnswers(q: Pick<TaskMessagesResponse, 'messages'> | null, open: Set<string | null>): RunnerMessage[] {
  const all = (q?.messages ?? []).filter(isCardAnswer).sort((a, b) => a.created_at - b.created_at || a.id - b.id)
  return all.filter((m, i) => (m.state === 'queued' || i === all.length - 1) && !(m.state === 'not_sent' && open.has(m.decision_code)))
}

export const askedBy = (decisions: Decision[] | undefined, code: string | null): Decision | null =>
  decisions?.find((d) => d.reply_code === code) ?? null
