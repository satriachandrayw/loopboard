import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { answerEnabled } from '../answerFlag'
import { ApiError, AuthError, apiGet, apiPost } from '../api'
import { announceChange } from '../format'
import { ANSWER, ANSWER_AT, ANSWER_POSTED_TO, ANSWER_TEXT_MAX } from '../decisionCopy'
import { optionIndex } from '../decisionPick'
import { formatAge, nowSeconds } from '../format'
import type { Decision } from '../types'
import CopyCode from './CopyCode'
import { RecommendedTag } from './DecisionTags'

type Outcome =
  | { kind: 'form' }
  | { kind: 'answered'; line: string }
  | { kind: 'already'; line: string }
  | { kind: 'stale' }
  | { kind: 'gone' }

const letter = (i: number) => String.fromCharCode(97 + i)
// The pick value of the Other choice: never a letter, so it can't name an option.
const OTHER = 'other'

// Send never waits forever: after this long the form says it failed and can be sent again (the server may
// still have saved it, and a second send then reads as already answered).
export const SEND_TIMEOUT_MS = 15000
function withTimeout<T>(p: Promise<T>, ms: number): Promise<T> {
  let t: ReturnType<typeof setTimeout> | undefined
  const timeout = new Promise<never>((_, reject) => {
    t = setTimeout(() => reject(new Error('timeout')), ms)
  })
  return Promise.race([p, timeout]).finally(() => clearTimeout(t))
}

function errorBody(e: unknown): { error?: unknown; detail?: unknown; decision?: Decision } {
  if (e instanceof ApiError && e.body && typeof e.body === 'object') return e.body as never
  return {}
}

// The owner's answer controls: pick an option (or type), then Send answer. Renders nothing unless the
// server said answering is on for this caller and the decision is open.
// onLive(true) only while the form or its answered/already line is on screen: those replace the plain
// how line. Anything else (no decision, not open, stale, switched off) reports false and the plain line stays.
// `decision`: the view the list already carries (Needs you sends it inline, null when the code has no decision).
// When it is given, no read is made. When it is not given, the view is read by code (TaskDetail, AnswerBox).
// `hint` false leaves out the `Pick one…` line with its reply code (the task page's card on the phone, whose header
// already names the code).
// `choices` false: the caller already lists the options (a Decisions row).
export default function AnswerControls({ code, decision, onAnswered, onLive, hint = true, choices = true }: {
  code: string; decision?: Decision | null; onAnswered?: () => void; onLive?: (live: boolean) => void; hint?: boolean; choices?: boolean
}) {
  const enc = encodeURIComponent(code)
  const [enabled, setEnabled] = useState(false)
  const [view, setView] = useState<Decision | null>(null)
  const [pick, setPick] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [outcome, setOutcome] = useState<Outcome>({ kind: 'form' })
  const inFlight = useRef(false)
  // Unique per form: the task page renders one decision twice (answer box and Decisions row).
  const textId = `answer-text-${useId()}`

  useEffect(() => {
    let cancelled = false
    void (async () => {
      if (!(await answerEnabled())) return
      if (decision !== undefined) {
        // Given inline: null means the code has no decision, so nothing to answer and no read.
        if (!cancelled && decision) {
          setView(decision)
          setEnabled(true)
        }
        return
      }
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
    // decision identity changes only when the list is reloaded; the form state (outcome, pick) is kept.
  }, [enc, decision])

  const live = enabled && !!view && (outcome.kind === 'answered' || outcome.kind === 'already' ||
    (outcome.kind === 'form' && view.status === 'open' && !view.answer_at))
  // Layout effect: the parent swaps its plain how line out in the same commit as the form appears, so the
  // two never show together (no one-frame flash, and no test race on a slow machine).
  useLayoutEffect(() => { onLive?.(live) }, [live, onLive])

  if (!enabled || !view) return null
  if (view.answer_at && outcome.kind === 'form') {
    const at = view.answer_at
    const label = ANSWER_AT.label(at.source, at.ref)
    if (at.source === 'paperclip' && at.url && view.status === 'open') {
      return (
        <>
          {/* A question card (loopboard#5): its choices as plain text, since they are pressed there, and the way there as
              the one button. Not under a Decisions row, which lists the options itself. */}
          {choices && !!view.options?.length && <p className="at-choices">{ANSWER_AT.choices(view.options)}</p>}
          <a className="btn at-btn" href={at.url} target="_blank" rel="noopener noreferrer">{ANSWER_AT.card(at.ref)}</a>
        </>
      )
    }
    return (
      <p className="s answer-at">
        {ANSWER_AT.lead}{' '}
        {at.url ? <a href={at.url} target="_blank" rel="noopener noreferrer">{`${label} ↗`}</a> : label}
      </p>
    )
  }
  const options = view.options ?? []
  const hasOptions = options.length > 0
  const postedTo = view.answer_posted_to
  // The agent's pick gets a tag on its own choice; nothing is preselected, he still taps to choose.
  const rec = optionIndex(options, view.pick)

  if (outcome.kind === 'answered') {
    return <p className="s answer-done" role="status">{outcome.line}</p>
  }
  if (outcome.kind === 'already') {
    return <p className="s answer-done" role="alert">{outcome.line}</p>
  }
  if (outcome.kind === 'gone') {
    return <p className="s answer-failed" role="alert">{ANSWER.gone}</p>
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
  // Typing: a decision with no options, or the Other choice on one with options. Either sends text alone.
  const typing = !hasOptions || pick === OTHER
  const valid = typing ? trimmed.length >= 1 && trimmed.length <= ANSWER_TEXT_MAX : pick !== null

  const send = async () => {
    if (inFlight.current || !valid) return
    inFlight.current = true
    setSending(true)
    setMessage(null)
    const body = typing
      ? { option: null, text: trimmed, expected_seq: view.seq }
      : { option: pick, text: null, expected_seq: view.seq }
    try {
      const out = await withTimeout(apiPost<Decision>(`/api/decisions/${enc}/answer`, body), SEND_TIMEOUT_MS)
      // Only a decision the server says is no longer open reads as saved; any other body is a failed send.
      if (!out || typeof out !== 'object' || !out.status || out.status === 'open') throw new Error('not saved')
      const age = nowSeconds() - (out.answered_at ?? nowSeconds())
      const when = age < 60 ? ANSWER.justNow : `${formatAge(age)} ago`
      const { answered_by: by, answered_via: via } = out
      const answer = out.answer ?? ''
      setOutcome({ kind: 'answered', line: ANSWER.answered(answer, by, via, when) })
      // One shared source: every open list and task page reloads on this event, so an answer from any pane
      // removes the row from Needs you at once. The line here stays until the view changes.
      announceChange()
      onAnswered?.()
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0
      const b = errorBody(e)
      if (status === 409 && b.error === 'already_answered' && b.decision) {
        const { answered_by: by, answered_via: via } = b.decision
        const answer = b.decision.answer ?? ''
        setOutcome({ kind: 'already', line: ANSWER.already(by, via, answer) })
      } else if (status === 409 && b.error === 'answer_at_source' && b.decision) {
        setView(b.decision) // its answer_at replaces the form with the link to the source
      } else if (status === 409 && b.error === 'stale_seq') {
        setOutcome({ kind: 'stale' })
      } else if (status === 404) {
        setOutcome({ kind: 'gone' })
      } else if (status === 422) {
        setMessage(typeof b.detail === 'string' ? b.detail : ANSWER.invalid)
      } else if (e instanceof AuthError) {
        setMessage(ANSWER.signedOut)
      } else if (e instanceof Error && e.message === 'timeout') {
        setMessage(ANSWER.timeout)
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
      {hint && (
        <p className="s answer-hint">
          {hasOptions ? ANSWER.hint() : ANSWER.hintText()}{' '}<span className="answer-code"><CopyCode code={code} /></span>
        </p>
      )}
      {hasOptions && (
        <fieldset className="answer-options" disabled={sending}>
          <legend>{ANSWER.pickLegend}</legend>
          {options.map((o, i) => (
            <label key={o} className="answer-option">
              <input type="radio" name={`answer-${code}`} value={letter(i)} checked={pick === letter(i)}
                onChange={() => setPick(letter(i))} />
              {/* The tag flows inline after the text, so a wrapped option keeps it beside its last word. */}
              <span>{o}{i === rec && <>{' '}<RecommendedTag /></>}</span>
            </label>
          ))}
          <label className="answer-option">
            <input type="radio" name={`answer-${code}`} value={OTHER} checked={pick === OTHER}
              onChange={() => setPick(OTHER)} />
            <span>{ANSWER.other}</span>
          </label>
        </fieldset>
      )}
      {typing && (
        <div className="answer-text">
          <label htmlFor={textId}>{ANSWER.textLabel}</label>
          {/* Focus on Other: he just chose to type. A text-only decision does not grab focus on load. */}
          <textarea id={textId} value={text} disabled={sending} rows={3} autoFocus={hasOptions}
            onChange={(e) => setText(e.target.value)} />
          <span className="s answer-count">{ANSWER.counter(trimmed.length)}</span>
        </div>
      )}
      <div className="btns">
        <button type="submit" className="copy" disabled={!valid || sending}>{sending ? ANSWER.sending : ANSWER.send}</button>
      </div>
      {message && <p className="s" role="alert">{message}</p>}
      {postedTo && (
        <p className="s answer-posted-to">
          {ANSWER_POSTED_TO.lead}{' '}
          {postedTo.url
            ? <a href={postedTo.url} target="_blank" rel="noopener noreferrer">{`${ANSWER_AT.label(postedTo.source, postedTo.ref)} ↗`}</a>
            : ANSWER_AT.label(postedTo.source, postedTo.ref)}
        </p>
      )}
    </form>
  )
}
