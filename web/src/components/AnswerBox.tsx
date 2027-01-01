import { createContext, useContext, useState, type ReactNode } from 'react'
import { useAnswerOn } from '../answerFlag'
import { plainQuestion } from '../cardAnswer'
import { codeName, OPEN_AT_SOURCE } from '../decisionCopy'
import AnswerControls from './AnswerControls'
import AskedIn from './AskedIn'
import CopyCode from './CopyCode'
import DecisionContext from './DecisionContext'
import Panel from './Panel'
import QuestionAnswer, { AskAbout } from './QuestionAnswer'
import { askedInWords } from '../openAsks'
import { WORDS, type Subject } from '../questionAnswer'
import type { Ask, Decision } from '../types'

export const KIND_LABEL: Record<string, string> = {
  decide: 'Decide', review: 'Review', release: 'Release', confirm: 'Confirm', later: 'Later',
}

export function KindLabel({ kind }: { kind: string }) {
  return <span className={`kind k-${kind}`}>{KIND_LABEL[kind] ?? kind}</span>
}

// True only while the answer controls are actually on screen (AnswerControls reports it). Question drops its
// plain how line only while this is true and the flag is on, so a card with no live form keeps its how line.
export const ControlsHere = createContext(false)

// Whether he may write to the agent about this D-code from here: not one answered where it was asked.
export const canAskAbout = (d: Decision | null | undefined): d is Decision => !!d && d.status === 'open' && (!d.answer_at || !!plainQuestion(d))

// The question with a leading `?`, then how to answer and the reply code with Copy (`how` false: neither).
export function Question({ ask, children, how = true }: { ask: Ask; children?: ReactNode; how?: boolean }) {
  // With the answer controls on, their own hint and code chip replace this plain line.
  const flagOn = useAnswerOn()
  const inBox = useContext(ControlsHere)
  // A question card answered here: its stored line points to Paperclip, and its form (in the row beside this one, in the
  // Needs you split) says what an answer does (loopboard#73).
  const controlsOn = flagOn && (inBox || (!!ask.decision?.card_form && !plainQuestion(ask.decision)))
  // Merge, Send back and Close answer this one, on its task: no code to take to a chat.
  const merge = flagOn && ask.auto && ask.ask_kind === 'review' && !ask.in_words
  return (
    <>
      {ask.missing_question && <span className="flag nq">No question recorded</span>}
      {ask.question && <p className="q">{ask.question}</p>}
      {!!ask.choices?.length && !controlsOn && <ul className="ask-choices" aria-label="Choices">{ask.choices.map((c, i) => <li key={i}>{c}</li>)}</ul>}
      {children}
      {/* Choices without a form say where to answer, also on the phone (loopboard#108). */}
      {(how || !!ask.choices?.length) && !controlsOn && (ask.answer_how || ask.reply_code) && (
        <div className="how">
          {merge ? <span>{WORDS.mergeHow}</span> : ask.answer_how && <span>{ask.answer_how}</span>}
          {!merge && ask.reply_code && codeName(ask.reply_code) === ask.reply_code && <CopyCode code={ask.reply_code} />}
        </div>
      )}
    </>
  )
}

// Task page and desktop detail: the answer box on top. `action` holds an existing button (Confirm done).
// `controls` false: the box shows the question read-only (the desktop split; the Needs-you card holds the live form).
// `title`: the task page's question card (design F), one amber-bordered panel with that header line.
// `compact`: the card on the phone leaves out the how-to-answer hint and the reply-code line, so the nudge box under
// it fits the first screen (the owner, 15 Dec 2026); its header still names the code.
// `subject`: the task or epic the question is on, so one without a D-code is answered here too, and he can write to its agent first
// (loopboard#130).
// `onAnswered`: called once his answer is saved. A decision view that carries its `seq` (the task page's open asks,
// loopboard#58) is given to the form as is, so each of several forms needs no read of its own.
export default function AnswerBox({ ask, action, controls = true, title, compact = false, here, subject, onAnswered }: {
  ask: Ask; action?: ReactNode; controls?: boolean; title?: ReactNode; compact?: boolean; here?: string; subject?: Subject; onAnswered?: (said?: string) => void
}) {
  const [live, setLive] = useState(false)
  const inline = ask.decision && ask.decision.seq != null ? ask.decision : undefined
  const words = controls && !!subject && askedInWords(ask)
  const body = (
    <>
      <Question ask={ask} how={!compact || words}>
        {/* The task page's card sits under the brief, which already says what is going on: it shows a decision's
            context only when there is one. */}
        {ask.decision && ((!title || ask.decision.context?.trim()) ? <DecisionContext decision={ask.decision} here={here} />
          : <AskedIn decision={ask.decision} className="s src-line" />)}
        {words ? <QuestionAnswer key={ask.question} subject={subject} choices={ask.choices} onLive={setLive} onAnswered={onAnswered} />
          : controls && ask.reply_code && <AnswerControls key={ask.reply_code} code={ask.reply_code} decision={inline}
            onAnswered={() => onAnswered?.()} onLive={setLive} hint={!compact} />}
        {controls && live && subject && !words && canAskAbout(ask.decision) && <AskAbout subject={subject} code={ask.decision.reply_code} />}
      </Question>
      {/* An issue assigned to him has no code and no form: its link is the way on. */}
      {controls && ask.url && !ask.reply_code && ask.ask_kind === 'decide' && (
        <a className="src-link" href={ask.url} target="_blank" rel="noopener noreferrer">{OPEN_AT_SOURCE}</a>
      )}
      {action && <div className="btns">{action}</div>}
    </>
  )
  return (
    <ControlsHere.Provider value={controls && live}>
      {title ? (
        <Panel title={title} tone={ask.waits_for || ask.optional ? undefined : 'you'} label="Your answer" className={`td-q${ask.optional ? ' quiet' : ''}`}><div className="panel-body">{body}</div></Panel>
      ) : (
        <section className="box ans" aria-label="Your answer">
          <h2 className="bh">Your answer</h2>
          {body}
        </section>
      )}
    </ControlsHere.Provider>
  )
}
