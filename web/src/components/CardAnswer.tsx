import { useId, useRef, useState } from 'react'
import { CircleAlert } from 'lucide-react'
import { errorBody, SEND_TIMEOUT_MS, withTimeout } from '../answerSend'
import { ApiError, AuthError, apiPost } from '../api'
import { shortTime } from '../brief'
import { answerBody, CARD, EMPTY, giveFailed, placeWords, TYPED_MAX, type Given } from '../cardAnswer'
import { ANSWER } from '../decisionCopy'
import { announceChange } from '../format'
import { sourceName } from '../sourceWords'
import type { AnswerBack, CardForm, CardOption, CardQuestion, Decision } from '../types'
import { RecommendedTag } from './DecisionTags'

const toggled = (all: string[], id: string) => (all.includes(id) ? all.filter((x) => x !== id) : [...all, id])

// Above the form of a question that is back: what he answered, and why it did not go.
export function AnswerCameBack({ back, source }: { back: AnswerBack; source?: string }) {
  return (
    <div className="ca-back" role="note">
      <CircleAlert aria-hidden="true" />
      <p><b>{CARD.back(back.text, shortTime(back.at))}</b>{' '}{placeWords(source).notSent(back.reason, back.evidence)}</p>
    </div>
  )
}

function Choice({ type, name, option: o, checked, disabled = false, rec = false, onChange }: {
  rec?: boolean; type: 'radio' | 'checkbox'; name: string; option: Pick<CardOption, 'label' | 'note'>; checked: boolean; disabled?: boolean; onChange: () => void
}) {
  return (
    <label className="answer-option">
      <input type={type} name={name} checked={checked} disabled={disabled} onChange={onChange} />
      <span>{o.label}{rec && <>{' '}<RecommendedTag /></>}{o.note && <span className="ca-note">{o.note}</span>}</span>
    </label>
  )
}

function Typed({ label, value, focus = false, onChange }: { label: string; value: string; focus?: boolean; onChange: (v: string) => void }) {
  const id = useId()
  return (
    <div className="answer-text">
      <label htmlFor={id}>{label}</label>
      <textarea id={id} value={value} rows={2} autoFocus={focus} onChange={(e) => onChange(e.target.value)} />
      {value.trim().length > TYPED_MAX - 200 && <span className="s answer-count">{`${value.trim().length}/${TYPED_MAX}`}</span>}
    </div>
  )
}

function QuestionField({ q, said, given: g, pick: rec, own, onChange }: { q: CardQuestion; said: boolean; given: Given; pick?: string; own: string; onChange: (g: Given) => void }) {
  const name = useId()
  const multi = q.mode === 'multi'
  const how = [q.required ? null : CARD.optional, multi ? CARD.several : null].filter(Boolean).join(', ')
  const pick = (id: string) => onChange(multi ? { ...g, options: toggled(g.options, id) } : { ...g, options: [id], own: false })
  return (
    <fieldset className="answer-options ca-q">
      {/* The card's one line above already asks it (`said`): then only a screen reader hears it again. */}
      <legend className={said && !how ? 'ca-said' : undefined}>{q.prompt}{how && <>{' '}<span className="ca-how">({how})</span></>}</legend>
      {q.note && <p className="ca-note">{q.note}</p>}
      {q.mode === 'text' ? <Typed label={CARD.ownLabel} value={g.text} onChange={(text) => onChange({ ...g, text })} /> : (
        <>
          {q.options.map((o) => (
            <Choice key={o.id} type={multi ? 'checkbox' : 'radio'} name={name} option={o} rec={o.id === rec} checked={g.options.includes(o.id)} onChange={() => pick(o.id)} />
          ))}
          {q.other && (
            <Choice type={multi ? 'checkbox' : 'radio'} name={name} option={{ label: own }} checked={g.own}
              onChange={() => onChange(multi ? { ...g, own: !g.own } : { ...g, options: [], own: true })} />
          )}
          {g.own && <Typed label={CARD.ownLabel} value={g.text} focus onChange={(text) => onChange({ ...g, text })} />}
        </>
      )}
    </fieldset>
  )
}

// A question card answered here (loopboard#73), with the agent's own words on every choice. The answer is only queued:
// our script presses it on the card in Paperclip, and the task says what became of it. `onChanged`: the question as the
// server has it now, when it can't be answered here any more.
export default function CardAnswer({ decision: d, form, onAnswered, onChanged }: {
  decision: Decision; form: CardForm; onAnswered?: () => void; onChanged: (d: Decision) => void
}) {
  const name = useId()
  const [side, setSide] = useState<'accept' | 'reject' | null>(null)
  const [ticked, setTicked] = useState<string[]>(form.selected ?? [])
  const [reason, setReason] = useState('')
  const [given, setGiven] = useState<Record<string, Given>>({})
  const [sending, setSending] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const inFlight = useRef(false)
  // The question he is looking at. A re-read that brings another version of it empties the form: a choice made for the
  // old words is never sent for the new ones. After an answer that was not sent, the question comes back the same way.
  const [seq, setSeq] = useState(d.seq)
  if (d.seq !== seq) {
    setSeq(d.seq)
    setSide(null)
    setTicked(form.selected ?? [])
    setGiven({})
    setMessage(done || form.not_sent || !(side || Object.keys(given).length) ? null : CARD.changed)
    setDone(null)
  }
  const source = d.answer_at?.gateway ? d.answer_at.source : undefined
  const place = placeWords(source)
  const ref = source ? sourceName(source) : d.answer_at?.ref ?? 'Paperclip'
  if (done) return <p className="s answer-done" role="status">{done}</p>

  const options = form.options ?? []
  const max = form.max ?? options.length
  const body = answerBody(form, side, ticked, reason, given)
  // Send is off: the one thing still missing, beside it.
  const missing = body ? null : form.type === 'questions' ? (Object.keys(given).length ? CARD.restFirst : CARD.pickFirst)
    : side === 'reject' && !reason.trim() ? CARD.whyFirst : CARD.pickFirst
  const send = async () => {
    if (inFlight.current || !body) return
    inFlight.current = true
    setSending(true)
    setMessage(null)
    try {
      const out = await withTimeout(apiPost<Decision>(`/api/decisions/${encodeURIComponent(d.reply_code)}/card-answer`,
        { ...body, expected_seq: seq }), SEND_TIMEOUT_MS)
      if (!out || typeof out !== 'object' || !out.status || out.status === 'open') throw new Error('not saved')
      setDone(CARD.queued(out.answer ?? '', ref))
      announceChange()
      onAnswered?.()
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0
      const b = errorBody(e)
      if (status === 409 && b.error === 'already_answered') {
        setDone(b.decision?.answer ? ANSWER.already(b.decision.answered_by, b.decision.answered_via, b.decision.answer) : ANSWER.gone)
        announceChange()
      } else if (giveFailed(status, b.error, source)) {
        setMessage(giveFailed(status, b.error, source))
      } else if (status === 409 && b.decision) {
        onChanged(b.decision) // stale: the new question, its form emptied; at its source: the link there
      } else if (status === 422) setMessage(typeof b.detail === 'string' ? b.detail : ANSWER.invalid)
      else if (status === 404) setMessage(ANSWER.gone)
      else if (e instanceof AuthError) setMessage(ANSWER.signedOut)
      else if (e instanceof Error && e.message === 'timeout') setMessage(ANSWER.timeout)
      else setMessage(ANSWER.failed)
    } finally {
      inFlight.current = false
      setSending(false)
    }
  }

  const back = form.not_sent
  const url = d.answer_at?.url
  return (
    <form className="answer-form ca" aria-label={CARD.formLabel} onSubmit={(e) => { e.preventDefault(); void send() }}>
      {back && <AnswerCameBack back={back} source={source} />}
      {form.cut && <p className="s ca-cut">{place.cut}</p>}
      <fieldset className="ca-fields" disabled={sending}>
        {form.type === 'confirm' ? (
          <div className="answer-options" role="radiogroup" aria-label={CARD.pick}>
            <Choice type="radio" name={name} option={{ label: form.accept ?? 'Confirm' }} rec={form.pick === 'accept'} checked={side === 'accept'} onChange={() => setSide('accept')} />
            {side === 'accept' && options.length > 0 && (
              <div className="answer-options ca-sub" role="group" aria-label={CARD.range(form.min ?? 0, max, options.length)}>
                <p className="ca-how">{CARD.range(form.min ?? 0, max, options.length)}</p>
                {options.map((o) => (
                  <Choice key={o.id} type="checkbox" name={`${name}-o`} option={o} checked={ticked.includes(o.id)}
                    disabled={!ticked.includes(o.id) && ticked.length >= max} onChange={() => setTicked(toggled(ticked, o.id))} />
                ))}
              </div>
            )}
            <Choice type="radio" name={name} option={{ label: form.reject ?? 'Decline' }} rec={form.pick === 'reject'} checked={side === 'reject'} onChange={() => setSide('reject')} />
            {side === 'reject' && form.reason !== 'no' && (
              <Typed label={`${form.reason_label ?? CARD.why}${form.reason === 'required' ? '' : ` (${CARD.optional})`}`} value={reason} onChange={setReason} />
            )}
          </div>
        ) : (form.questions ?? []).map((q) => (
          <QuestionField key={q.id} q={q} pick={form.questions!.length === 1 ? form.pick : undefined} own={place.own} said={q.prompt === d.question} given={given[q.id] ?? EMPTY} onChange={(g) => setGiven((prev) => ({ ...prev, [q.id]: g }))} />
        ))}
      </fieldset>
      <p className="s ca-only">{CARD.only}</p>
      <div className="btns">
        <button type="submit" className="copy ca-send" disabled={!body || sending}>{sending ? CARD.sending : CARD.send}</button>
        {missing && <span className="ca-how">{missing}</span>}
        {url && <a className="ca-see" href={url} target="_blank" rel="noopener noreferrer">{place.see}</a>}
      </div>
      {message && <p className="s" role="alert">{message}</p>}
    </form>
  )
}
