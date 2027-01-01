// A question in words without a D-code, answered on the board (loopboard#130): what the forms read, and their words.
import { useCallback, useEffect, useState } from 'react'
import { personName } from './activity'
import { answerEnabled } from './answerFlag'
import { apiGet } from './api'
import { shortTime } from './brief'
import { ANSWER } from './decisionCopy'
import { REFRESH_EVENT } from './format'
import { useLiveRefresh } from './liveRefresh'
import { PAPER, notSent } from './paperNote'
import type { Ask, QuestionMessage, QuestionRead, QuestionTo } from './types'

export interface Subject { kind: 'task' | 'epic'; key: string }
export const QUESTION_TEXT_MAX = 1000

export const questionPath = (s: Subject, code?: string) =>
  `/api/${s.kind}s/${encodeURIComponent(s.key)}/question${code ? `?code=${encodeURIComponent(code)}` : ''}`

// The board takes the answer itself: asked in words, with no decision behind it. One with none recorded takes only a message.
export const askedInWords = (a: Pick<Ask, 'decision' | 'in_words' | 'missing_question'>): boolean => !a.decision && !!(a.in_words || a.missing_question)

const name = (agent: string) => personName(`agent:${agent}`)
export const reader = (to: QuestionTo): string => name((to.through ?? to.agent)!)

export const WORDS = {
  formLabel: 'Answer this question',
  // Who gets the answer, said before he sends it.
  goes: (to: QuestionTo, what: Subject['kind']): string => !to.through ? `Goes to ${name(to.agent!)}, the agent responsible for this ${what}.`
    : to.agent ? `Goes to ${name(to.through)}, who hands it to ${name(to.agent)}, the agent responsible for this ${what}.`
    : `No agent has this ${what} yet, so it goes to ${name(to.through)}, who hands it on.`,
  asker: 'Goes to the agent that asked this.',
  // The way to write without answering.
  ask: (to: QuestionTo) => `Ask ${reader(to)} something first`,
  askLabel: (to: QuestionTo) => `Your message to ${reader(to)}`,
  askOpen: 'This is not your answer: the question stays open.',
  askSend: 'Send message',
  askClose: 'Close',
  nothing: 'No question is recorded here. Ask what is needed from you.',
  over: (n: number) => `${n}/${QUESTION_TEXT_MAX}`,
  changed: 'The question changed while you wrote. Read the new one above; your text is kept.',
  already: 'You answered this already. Nothing more was sent.',
  refused: 'It was not sent: this cannot take a message right now. Your text is kept; reload the page to see where it stands.',
  noAnswer: 'Loopboard can\u2019t reach the service that sends it, so it may not be saved. Your text is kept: send it again in a minute.',
  title: { answer: 'Your answer', ask: 'Your message' },
  state: { queued: 'Sent', delivered: 'Delivered', acted: 'Replied', not_sent: 'Not delivered' } as Record<QuestionMessage['state'], string>,
  earlier: (n: number) => `Show ${n} earlier`,
  mergeHow: 'Answer it with Merge, Send back or Close on its task.',
}

const both = (m: QuestionTo) => m.through && m.agent ? `${name(m.through)}, who hands it to ${name(m.agent)}` : reader(m)

// Where a message he sent stands, in one line.
export function standing(m: QuestionMessage, now: number): string {
  if (m.state === 'not_sent') {
    return `${reader(m)} did not get it: ${notSent(m.not_sent_reason)}${m.kind === 'answer' ? ' The question is open again.' : ''}`
  }
  if (m.state === 'acted') return `${reader(m)} acted on it ${shortTime(m.acted_at!, now)}${m.reply ? '.' : ' and wrote no reply.'}`
  if (m.state === 'delivered') return `${reader(m)} has it since ${shortTime(m.delivered_at!, now)}. The reply shows here.`
  return `On its way to ${both(m)}. The reply shows here.`
}
export const replied = (m: QuestionMessage, now: number) => PAPER.replied(m.reply_by ? personName(m.reply_by) : reader(m), shortTime(m.acted_at!, now))
export const sentWords = (m: QuestionMessage) => `Answer sent to ${both(m)}.`

// The words of a refused send.
export function refusedWords(status: number, error: unknown, timeout: boolean, signedOut: boolean): string {
  if (signedOut) return ANSWER.signedOut
  if (timeout) return ANSWER.timeout
  if (status === 503) return WORDS.noAnswer
  if (status === 409) return error === 'changed' ? WORDS.changed : error === 'already_answered' ? WORDS.already : WORDS.refused
  return status === 422 ? ANSWER.invalid : ANSWER.failed
}

// What is asked and who gets it, read once the form opens and again after every change. `undefined` while it loads, null when nothing
// can be sent from here.
export function useQuestion(path: string | null) {
  const [read, setRead] = useState<{ path: string; state: QuestionRead | null } | null>(null)
  const load = useCallback(async () => {
    if (!path || !(await answerEnabled())) {
      if (path) setRead({ path, state: null })
      return
    }
    try {
      const d = await apiGet<QuestionRead>(path)
      setRead({ path, state: d?.can_send && d.to ? d : null })
    } catch {
      setRead((was) => (was?.path === path ? was : { path, state: null }))
    }
  }, [path])
  useEffect(() => {
    void load()
    const again = () => void load()
    window.addEventListener(REFRESH_EVENT, again)
    return () => window.removeEventListener(REFRESH_EVENT, again)
  }, [load])
  const state = read && read.path === path ? read.state : undefined
  useLiveRefresh(load, !!state?.messages.some((m) => m.state === 'queued' || m.state === 'delivered'))
  return { state, load }
}
