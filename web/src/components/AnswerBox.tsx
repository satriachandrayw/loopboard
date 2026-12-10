import { createContext, useContext, type ReactNode } from 'react'
import { useAnswerOn } from '../answerFlag'
import AnswerControls from './AnswerControls'
import CopyCode from './CopyCode'
import type { Ask } from '../types'

export const KIND_LABEL: Record<string, string> = {
  decide: 'Decide', review: 'Review', release: 'Release', confirm: 'Confirm', later: 'Later',
}

export function KindLabel({ kind }: { kind: string }) {
  return <span className={`kind k-${kind}`}>{KIND_LABEL[kind] ?? kind}</span>
}

// True inside AnswerBox, the only place the answer controls render (a Needs-you list card has none).
const ControlsHere = createContext(false)

// The question with a leading `?`, then how to answer and the reply code with Copy.
export function Question({ ask, children }: { ask: Ask; children?: ReactNode }) {
  // With the answer controls on, their own hint and code chip replace this plain line.
  const flagOn = useAnswerOn()
  const inBox = useContext(ControlsHere)
  const controlsOn = flagOn && inBox
  return (
    <>
      {ask.missing_question && <span className="flag nq">No question recorded</span>}
      {ask.question && <p className="q">{ask.question}</p>}
      {children}
      {!controlsOn && (ask.answer_how || ask.reply_code) && (
        <div className="how">
          {ask.answer_how && <span>{ask.answer_how}</span>}
          {ask.reply_code && <CopyCode code={ask.reply_code} />}
        </div>
      )}
    </>
  )
}

// Task page and desktop detail: the answer box on top. `action` holds an existing button (Confirm done).
export default function AnswerBox({ ask, action }: { ask: Ask; action?: ReactNode }) {
  return (
    <ControlsHere.Provider value={true}>
      <section className="box ans" aria-label="Your answer">
        <h2 className="bh">Your answer</h2>
        <Question ask={ask}>{ask.reply_code && <AnswerControls code={ask.reply_code} />}</Question>
        {action && <div className="btns">{action}</div>}
      </section>
    </ControlsHere.Provider>
  )
}
