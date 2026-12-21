import { useEffect, useRef, useState } from 'react'
import { Info } from 'lucide-react'
import { answerEnabled } from '../answerFlag'
import { ApiError, AuthError, apiGet, apiPost } from '../api'
import { ANSWER, ANSWER_AT } from '../decisionCopy'
import { optionIndex } from '../decisionPick'
import { announceChange, formatAge, nowSeconds } from '../format'
import { ACTIONS } from '../runnerQueueCopy'
import type { FollowUpDecision } from '../taskActions'
import type { Decision } from '../types'
import AnswerControls from './AnswerControls'
import DecisionContext from './DecisionContext'
import { RecommendedTag } from './DecisionTags'

const letter = (i: number) => String.fromCharCode(97 + i)

type Done = { line: string; role: 'status' | 'alert' }

// One question its agent asked after his Merge, Close or Send back (loopboard#57 part 2, design A), asked inside the
// task page's Actions panel: the question, its options as the panel's buttons (the agent's pick marked Recommended),
// then its context. A tap opens one more ask, as Merge and Close do; Send answer goes through the decision's answer
// route (POST /api/decisions/{code}/answer), the same as the answer form everywhere else. With the route switched
// off the buttons stay, disabled, and say where to answer instead. A question with no options gets the plain form.
export default function FollowUpAsk({ decision: d, agent, onAnswered, onAuth }: {
  decision: FollowUpDecision; agent: string; onAnswered: () => Promise<void>; onAuth: () => void
}) {
  const enc = encodeURIComponent(d.reply_code)
  // null until /api/health says; then the read view (it carries the seq the route checks), or false when off.
  const [view, setView] = useState<Decision | false | null>(null)
  const [chosen, setChosen] = useState<number | null>(null)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<Done | null>(null)
  const inFlight = useRef(false)

  useEffect(() => {
    let cancelled = false
    void (async () => {
      if (!(await answerEnabled())) {
        if (!cancelled) setView(false)
        return
      }
      try {
        const v = await apiGet<Decision>(`/api/decisions/${enc}`)
        if (!cancelled) setView(v)
      } catch {
        if (!cancelled) setView(false)
      }
    })()
    return () => { cancelled = true }
  }, [enc])

  const options = d.options ?? []
  const rec = optionIndex(options, d.pick)
  const at = view ? view.answer_at : null

  const send = async (i: number) => {
    if (inFlight.current || !view) return
    inFlight.current = true
    setSending(true)
    setError(null)
    try {
      const out = await apiPost<Decision>(`/api/decisions/${enc}/answer`, { option: letter(i), text: null, expected_seq: view.seq })
      const age = nowSeconds() - (out.answered_at ?? nowSeconds())
      setDone({ line: ANSWER.answered(out.answer ?? '', out.answered_by, out.answered_via, age < 60 ? ANSWER.justNow : `${formatAge(age)} ago`),
        role: 'status' })
      announceChange()
      await onAnswered()
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0
      const b = (e instanceof ApiError && e.body && typeof e.body === 'object' ? e.body : {}) as
        { error?: string; detail?: unknown; decision?: Decision }
      if (e instanceof AuthError) onAuth()
      else if (status === 409 && b.error === 'already_answered' && b.decision) {
        setDone({ line: ANSWER.already(b.decision.answered_by, b.decision.answered_via, b.decision.answer ?? ''), role: 'alert' })
      } else if (status === 409 && b.error === 'answer_at_source' && b.decision) setView(b.decision)
      else if (status === 409 && b.error === 'stale_seq') setError(ANSWER.stale)
      else if (status === 422) setError(typeof b.detail === 'string' ? b.detail : ANSWER.invalid)
      else setError(ANSWER.failed)
    } finally {
      inFlight.current = false
      setSending(false)
    }
  }

  let answer = null
  if (done) answer = <p className="s answer-done" role={done.role}>{done.line}</p>
  else if (at) {
    const label = ANSWER_AT.label(at.source, at.ref)
    answer = (
      <p className="ta-why"><Info aria-hidden="true" /><span>{ACTIONS.followUpAt}{' '}
        {at.url ? <a href={at.url} target="_blank" rel="noopener noreferrer">{`${label} ↗`}</a> : label}</span></p>
    )
  } else if (!options.length) {
    answer = view ? <AnswerControls code={d.reply_code} decision={view} onAnswered={() => void onAnswered()} hint={false} />
      : view === false ? <p className="ta-why"><Info aria-hidden="true" /><span>{ACTIONS.followUpOff(d.reply_code)}</span></p> : null
  } else {
    const main = rec ?? 0
    answer = (
      <>
        <div className="ta-line fu-opts" role="group" aria-label={`Answer ${d.reply_code}`}>
          {options.map((o, i) => (
            <button key={o} type="button" className={`btn ta-btn fu-opt${i === main ? ' ta-main' : ' g'}`}
              disabled={!view || sending} aria-pressed={chosen === i} onClick={() => { setError(null); setChosen(chosen === i ? null : i) }}>
              <span>{o}</span>
              {i === rec && <RecommendedTag />}
            </button>
          ))}
        </div>
        {view && chosen !== null && (
          <div className="ta-form ta-confirm">
            <p className="ta-ask">{ACTIONS.followUpAsk(d.reply_code, options[chosen], agent)}</p>
            <div className="ta-line">
              <button type="button" className="btn ta-btn ta-main" disabled={sending} onClick={() => void send(chosen)}>
                {sending ? ANSWER.sending : ANSWER.send}
              </button>
              <button type="button" className="btn g ta-btn" onClick={() => setChosen(null)}>{ACTIONS.keep}</button>
            </div>
          </div>
        )}
        {view === false && <p className="ta-why"><Info aria-hidden="true" /><span>{ACTIONS.followUpOff(d.reply_code)}</span></p>}
      </>
    )
  }
  return (
    <div className="fu" data-code={d.reply_code}>
      <p className="q">{d.question}</p>
      {answer}
      {error && <p className="ta-why nudge-refused" role="alert">{error}</p>}
      {d.context?.trim() && <DecisionContext decision={d} />}
    </div>
  )
}
