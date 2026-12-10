import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { answerEnabled } from '../answerFlag'
import { ApiError, apiGet, apiPost } from '../api'
import { ANSWER, ANSWER_TEXT_MAX } from '../decisionCopy'
import { formatAge, nowSeconds } from '../format'
import type { Decision } from '../types'
import CopyCode from './CopyCode'

type Outcome =
  | { kind: 'form' }
  | { kind: 'answered'; line: string }
  | { kind: 'already'; line: string }
  | { kind: 'stale' }

// Reports whether AnswerControls is actually showing something (it renders nothing for an unknown code or
// a closed decision), so the plain how line stays until it is. Provided by AnswerSlot.
export const ControlsShown = createContext<(shown: boolean) => void>(() => {})

const letter = (i: number) => String.fromCharCode(97 + i)

function errorBody(e: unknown): { error?: unknown; detail?: unknown; decision?: Decision } {
  if (e instanceof ApiError && e.body && typeof e.body === 'object') return e.body as never
  return {}
}

// The owner's answer controls: pick an option (or type), then Send answer. Renders nothing unless the
// server said answering is on for this caller and the decision is open.
export default function AnswerControls({ code, onAnswered }: { code: string; onAnswered?: () => void }) {
  const enc = encodeURIComponent(code)
  const [enabled, setEnabled] = useState(false)
  const [view, setView] = useState<Decision | null>(null)
  const [pick, setPick] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [outcome, setOutcome] = useState<Outcome>({ kind: 'form' })
  const inFlight = useRef(false)

  useEffect(() => {
    let cancelled = false
    void (async () => {
      if (!(await answerEnabled())) return
      try {
        const d = await apiGet<Decision>(`/api/decisions/${enc}`)
        if (!cancelled) {
          setView(d)
          setEnabled(true)
        }
      } catch {
        // no decision to answer: show nothing
      }
    })()
    return () => {
      cancelled = true
    }
  }, [enc])

  const setShown = useContext(ControlsShown)
  const visible = enabled && !!view && (outcome.kind !== 'form' || view.status === 'open')
  useEffect(() => {
    setShown(visible)
    return () => setShown(false)
  }, [visible, setShown])

  if (!enabled || !view) return null
  const options = view.options ?? []
  const hasOptions = options.length > 0

  if (outcome.kind === 'answered') {
    return <p className="s answer-done" role="status">{outcome.line}</p>
  }
  if (outcome.kind === 'already') {
    return <p className="s answer-done" role="alert">{outcome.line}</p>
  }
  if (outcome.kind === 'stale') {
    return (
      <div className="answer-stale">
        <p className="s" role="alert">{ANSWER.stale}</p>
        <button type="button" className="copy" onClick={() => window.location.reload()}>{ANSWER.reload}</button>
      </div>
    )
  }
  if (view.status !== 'open') return null

  const trimmed = text.trim()
  const valid = hasOptions ? pick !== null : trimmed.length >= 1 && trimmed.length <= ANSWER_TEXT_MAX

  const send = async () => {
    if (inFlight.current || !valid) return
    inFlight.current = true
    setSending(true)
    setMessage(null)
    const body = hasOptions
      ? { option: pick, text: null, expected_seq: view.seq }
      : { option: null, text: trimmed, expected_seq: view.seq }
    try {
      const out = await apiPost<Decision>(`/api/decisions/${enc}/answer`, body)
      const age = nowSeconds() - (out.answered_at ?? nowSeconds())
      const when = age < 60 ? ANSWER.justNow : `${formatAge(age)} ago`
      const { answered_by: by, answered_via: via } = out
      const answer = out.answer ?? ''
      setOutcome({ kind: 'answered', line: ANSWER.answered(answer, by, via, when) })
      onAnswered?.()
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0
      const b = errorBody(e)
      if (status === 409 && b.error === 'already_answered' && b.decision) {
        const { answered_by: by, answered_via: via } = b.decision
        const answer = b.decision.answer ?? ''
        setOutcome({ kind: 'already', line: ANSWER.already(by, via, answer) })
      } else if (status === 409 && b.error === 'stale_seq') {
        setOutcome({ kind: 'stale' })
      } else if (status === 404) {
        setEnabled(false)
      } else if (status === 422) {
        setMessage(typeof b.detail === 'string' ? b.detail : ANSWER.invalid)
      } else {
        setMessage(ANSWER.failed)
      }
    } finally {
      inFlight.current = false
      setSending(false)
    }
  }

  return (
    <form className="answer-form" aria-label={ANSWER.formLabel} onSubmit={(e) => { e.preventDefault(); void send() }}>
      <p className="s answer-hint">
        {hasOptions ? ANSWER.hint() : ANSWER.hintText()}{' '}<span className="answer-code"><CopyCode code={code} /></span>
      </p>
      {hasOptions ? (
        <fieldset className="answer-options" disabled={sending}>
          <legend>{ANSWER.pickLegend}</legend>
          {options.map((o, i) => (
            <label key={o} className="answer-option">
              <input type="radio" name={`answer-${code}`} value={letter(i)} checked={pick === letter(i)}
                onChange={() => setPick(letter(i))} />
              <span>{o}</span>
            </label>
          ))}
        </fieldset>
      ) : (
        <div className="answer-text">
          <label htmlFor={`answer-text-${code}`}>{ANSWER.textLabel}</label>
          <textarea id={`answer-text-${code}`} value={text} disabled={sending} rows={3}
            onChange={(e) => setText(e.target.value)} />
          <span className="s answer-count">{ANSWER.counter(trimmed.length)}</span>
        </div>
      )}
      <div className="btns">
        <button type="submit" className="copy" disabled={!valid || sending}>{sending ? ANSWER.sending : ANSWER.send}</button>
      </div>
      {message && <p className="s" role="alert">{message}</p>}
    </form>
  )
}
