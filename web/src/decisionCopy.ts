import { answerAt as sourceAt, CARRIED, placeKind, plainItem, siteName, sourceName } from './sourceWords'
import type { AskedInPlace } from './types'

// Every string the decision UI shows (read-only phase).
export const DECISIONS_HEADING = 'Decisions'
export const DECISION_OPEN_ONE = '1 decision open'
export const DECISION_OPEN_MANY = '{n} decisions open'

// The agent's pick, tagged on that option (or a line of its own when the decision has no options). It is a
// recommendation, never a choice: he still taps to choose.
export const RECOMMENDED = 'Recommended'
export const recommendedLine = (pick: string) => `${RECOMMENDED}: ${pick}`
// On an answered decision, the option he chose.
export const YOUR_ANSWER = 'Your answer'
export const DECISION_VIA_LABEL = 'via'
export const DECISION_TARGET_LABEL = 'target'
export const DECISION_EVIDENCE_LABEL = 'outcome'

// Decision context (why it is asked, what each option means, where it came from).
export const CONTEXT_HEADING = 'Context'
export const CONTEXT_NONE = 'No context recorded'
export const CONTEXT_DRAFTED = 'drafted from chat'
export const CONTEXT_SOURCE_LABEL = 'Source'

// Where a decision was asked, by the name the owner knows the place by.
const ASKED_IN: Record<AskedInPlace['kind'], { named: string; unnamed: string }> = {
  orca_chat: { named: 'Asked in the Orca chat', unnamed: 'Asked in an Orca chat' },
  orca_worker: { named: 'Asked by the Orca worker', unnamed: 'Asked by an Orca worker' },
  telegram: { named: 'Asked in the Telegram topic', unnamed: 'Asked in Telegram' },
  chat: { named: 'Asked in the chat', unnamed: 'Asked in a chat' },
  run: { named: 'Asked by the agent run', unnamed: 'Asked by an agent run' },
  topic: { named: 'Asked in the topic', unnamed: 'Asked in a topic' },
  job: { named: 'Asked by the job', unnamed: 'Asked by a scheduled job' },
}
// `source`: the source of a question that came through the gateway.
export function askedInText(place: AskedInPlace, source?: string): string | null {
  const copy = ASKED_IN[placeKind(place.kind, source)]
  if (!copy) return null
  return place.name ? `${copy.named} “${place.name}”` : copy.unnamed
}

export const DECISION_STATUS_TEXT: Record<string, string> = {
  open: 'open', answered: 'answered', done: 'done', failed: 'failed', moot: 'moot',
  expired: 'expired', dropped: 'dropped',
}

// Whether an answer given in Loopboard has reached the agent that asked (its first decision.delivered event).
export const ANSWER_DELIVERY = {
  waiting: 'answered, waiting for the agent',
  delivered: (when: string) => `answered, delivered at ${when}`,
  tooLate: 'answered, arrived too late: the agent had already closed this question',
}

// A decision owned by its source is answered there, not here.
export const ANSWER_AT = {
  lead: 'Answer this at its source:',
  label: (source: string, ref: string) => plainItem(source, ref) ?? `${sourceAt(source)} ${ref}`,
  card: (source: string, ref: string) => `Answer ${ref} in ${siteName(source)} ↗`,
  // A question that can't be answered here: one line, then the choices as a list.
  there: (source: string) => `You answer this one in ${siteName(source)}.`,
}
// Whether a person can reply with this code. One the board or a connector made up for a question that has none (`pc:`,
// `q:`) names nothing to anybody.
export const canReply = (code: string | null | undefined): boolean => !/^(pc|q):/.test(code ?? '')
// What a decision is called on screen: its reply code, or for a question card on a Paperclip issue (a code nobody can
// reply to) the issue it is on.
export const codeName = (code: string | null | undefined, at?: { source: string; ref: string } | null): string | null =>
  canReply(code) ? code ?? null : at ? ANSWER_AT.label(at.source, at.ref) : code?.startsWith('pc:') ? sourceName(CARRIED) : 'Question'
export const moreQuestions = (n: number) => `${n} more question${n === 1 ? '' : 's'} on this task`
// A Hermes ask that names a card, PR or issue: answered here, and Hermes posts the answer there afterwards.
export const ANSWER_POSTED_TO = { lead: 'Answer is also posted to' }
// A Needs-you row whose question lives on a card, PR or approval links there.
export const OPEN_AT_SOURCE = 'Open at the source ↗'

// Answer controls (owner answers in the web UI).
export const ANSWER_TEXT_MAX = 300

export function viaCopy(via: string | null): string {
  if (!via) return ''
  if (via === 'telegram') return 'via Telegram'
  if (via === 'loopboard') return 'in Loopboard'
  if (via === 'chat') return 'in a chat'
  return `via ${via}`
}

// Only the owner answers, so a `human:` answerer is never named; an `agent:` value is, so it stands out.
export function byCopy(by: string | null): string {
  const raw = (by ?? '').trim()
  if (!raw || raw.startsWith('human:')) return ''
  const name = raw.replace(/^agent:/, '').trim()
  return name ? `by ${name}` : ''
}

const joinWords = (...parts: string[]) => parts.filter(Boolean).join(' ')

export const ANSWER = {
  send: 'Send answer',
  sending: 'Sending…',
  formLabel: 'Answer this decision',
  pickLegend: 'Pick one',
  textLabel: 'Your answer',
  // The last choice on a decision with options: answer in his own words instead.
  other: 'Other (type your answer)',
  counter: (n: number) => `${n}/300`,
  failed: 'The answer did not send. Try again.',
  // Each says the answer is not saved (loopboard#58): a failed send never looks saved.
  timeout: 'No reply from the server, so the answer may not be saved. Send it again to check.',
  signedOut: 'Your sign-in ran out, so the answer is not saved. Copy your answer, reload the page to sign in, then send it again.',
  gone: 'Not saved: answering is off here, or this question is gone. Reload the page to see where it stands.',
  invalid: 'That answer was not accepted.',
  stale: 'This decision changed. Reload to see it.',
  reload: 'Reload',
  justNow: 'just now',
  hint: () => 'Pick one, then Send answer. Or reply in Telegram with',
  hintText: () => 'Type your answer, then Send answer. Or reply in Telegram with',
  // A source on the gateway: a reply reaches it only where it asked (named in the line above), with the question's code.
  hintHere: (reply: string) => `Pick one, then Send answer.${reply}`,
  hintTextHere: (reply: string) => `Type your answer, then Send answer.${reply}`,
  replyThere: (asked: boolean) => (asked ? ' Or reply where it was asked with' : ' Its code is'),
  already: (by: string | null, via: string | null, answer: string) =>
    `${joinWords('Already answered', byCopy(by), viaCopy(via))}: ${answer}`,
  answered: (answer: string, by: string | null, via: string | null, when: string) =>
    `Answered: ${answer} · ${[byCopy(by), viaCopy(via), when].filter(Boolean).join(' · ')}`,
}
