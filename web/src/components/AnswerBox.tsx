import { createContext, useContext, useState, type ReactNode } from 'react'
import { useAnswerOn } from '../answerFlag'
import AnswerControls, { ControlsShown } from './AnswerControls'
import CopyCode from './CopyCode'
import type { Ask } from '../types'

export const KIND_LABEL: Record<string, string> = {
  decide: 'Decide', review: 'Review', release: 'Release', confirm: 'Confirm', later: 'Later',
}

export function KindLabel({ kind }: { kind: string }) {
  return <span className={`kind k-${kind}`}>{KIND_LABEL[kind] ?? kind}</span>
}

// True where the answer controls render: AnswerBox and a Needs-you decision card.
export const ControlsHere = createContext(false)

const ShownNow = createContext(false)

// Marks where answer controls may render and keeps the plain how line until they do.
export function AnswerSlot({ enabled, children }: { enabled: boolean; children: ReactNode }) {
  const [shown, setShown] = useState(false)
  return (
    <ControlsHere.Provider value={enabled}>
      <ControlsShown.Provider value={setShown}>
        <ShownNow.Provider value={shown}>{children}</ShownNow.Provider>
      </ControlsShown.Provider>
    </AnswerSlot>
  )
}

// The question with a leading `?`, then how to answer and the reply code with Copy.
export function Question({ ask, children }: { ask: Ask; children?: ReactNode }) {
  // With the answer controls on, their own hint and code chip replace this plain line.
  const flagOn = useAnswerOn()
  const inBox = useContext(ControlsHere)
  const shown = useContext(ShownNow)
  const controlsOn = flagOn && inBox && shown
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
// `controls={false}` shows the question read-only (the desktop side panel, where the card holds the form).
export default function AnswerBox({ ask, action, controls = true }: { ask: Ask; action?: ReactNode; controls?: boolean }) {
  return (
    <AnswerSlot enabled={controls}>
      <section className="box ans" aria-label="Your answer">
        <h2 className="bh">Your answer</h2>
        <Question ask={ask}>{controls && ask.reply_code && <AnswerControls code={ask.reply_code} />}</Question>
        {action && <div className="btns">{action}</div>}
      </section>
    </ControlsHere.Provider>
  )
}
