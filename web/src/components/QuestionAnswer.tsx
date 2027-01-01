import { useId, useLayoutEffect, useRef, useState } from 'react'
import { CircleAlert, Clock, Send } from 'lucide-react'
import { errorBody, SEND_TIMEOUT_MS, withTimeout } from '../answerSend'
import { ApiError, apiPost, AuthError } from '../api'
import { shortTime } from '../brief'
import { ANSWER } from '../decisionCopy'
import { announceChange, fmtWib, nowSeconds } from '../format'
import { QUESTION_TEXT_MAX, questionPath, refusedWords, replied, sentWords, standing, useQuestion, WORDS, type Subject } from '../questionAnswer'
import type { QuestionMessage, QuestionRead } from '../types'
import Panel from './Panel'

// Sends one answer or message. The text stays until the server has it; a second tap before that sends nothing.
function useSend(subject: Subject, state: QuestionRead | null | undefined, onSent: (m: QuestionMessage) => void) {
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const inFlight = useRef(false)
  const send = async (kind: 'answer' | 'ask', text: string) => {
    if (inFlight.current || !state?.question) return
    inFlight.current = true
    setSending(true)
    setError(null)
    try {
      const out = await withTimeout(apiPost<QuestionMessage>(questionPath(subject),
        { kind, text, question: state.question, ...(kind === 'ask' && state.code && !state.answerable ? { code: state.code } : {}) }), SEND_TIMEOUT_MS)
      if (!out || !out.id) throw new Error('not saved')
      onSent(out)
      announceChange()
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0
      const why = errorBody(e).error
      setError(refusedWords(status, why, e instanceof Error && e.message === 'timeout', e instanceof AuthError))
      if (status === 409) announceChange()
    } finally {
      inFlight.current = false
      setSending(false)
    }
  }
  return { sending, error, setError, send }
}

function Words({ label, value, disabled, focus = false, onChange }: { label: string; value: string; disabled: boolean; focus?: boolean; onChange: (v: string) => void }) {
  const id = useId()
  const n = value.trim().length
  return (
    <div className="answer-text">
      <label htmlFor={id}>{label}</label>
      <textarea id={id} value={value} rows={3} disabled={disabled} autoFocus={focus} onChange={(e) => onChange(e.target.value)} />
      {n > QUESTION_TEXT_MAX - 200 && <span className="s answer-count">{WORDS.over(n)}</span>}
    </div>
  )
}

const fits = (text: string) => text.trim().length > 0 && text.trim().length <= QUESTION_TEXT_MAX

// What he wrote, where it stands and what came back.
function Message({ m, asked = true }: { m: QuestionMessage; asked?: boolean }) {
  const now = nowSeconds()
  const bad = m.state === 'not_sent'
  return (
    <div className="qm">
      {asked && <p className="pn-asked">{m.question}</p>}
      <p className="pn-text"><time className="pn-at" dateTime={new Date(m.created_at * 1000).toISOString()} title={fmtWib(m.created_at)}>{shortTime(m.created_at, now)}</time>{m.text}</p>
      {!m.reply && (
        <p className={`pn-line${bad ? ' pn-bad' : ''}`}>{bad ? <CircleAlert aria-hidden="true" /> : <Clock aria-hidden="true" />}<span>{standing(m, now)}</span></p>
      )}
      {m.reply && (
        <section className="pn-reply" aria-label="Reply">
          <h3>{replied(m, now)}</h3>
          <p>{m.reply}</p>
        </section>
      )}
    </div>
  )
}

const TONE: Record<QuestionMessage['state'], string> = { queued: 'st-todo', delivered: 'st-in_progress', acted: 'st-done', not_sent: 'st-blocked' }

// On the task or epic page, once the question itself is gone: his answer, that it was sent, and the agent's reply. `open`: the
// question a form above still asks, which shows its own messages.
export function QuestionMessages({ messages, open }: { messages?: QuestionMessage[]; open?: (string | null)[] }) {
  const [all, setAll] = useState(false)
  const rows = (messages ?? []).filter((m) => !open?.includes(m.question))
  if (!rows.length) return null
  // What he wrote before stays folded, unless the agent never answered it.
  const first = rows[0]
  const shown = all ? rows : rows.filter((m, i) => i === 0 || (i < 3 && !m.reply && m.state !== 'not_sent'))
  return (
    <Panel title={WORDS.title[first.kind]} className="pn" aside={<span className={`status ${TONE[first.state]}`}>{WORDS.state[first.state]}</span>}>
      <div className="panel-body">
        {shown.map((m) => <Message key={m.id} m={m} />)}
        {shown.length < rows.length && <button type="button" className="qa-link" onClick={() => setAll(true)}>{WORDS.earlier(rows.length - shown.length)}</button>}
      </div>
    </Panel>
  )
}

// Writing to the agent without answering, for example to ask what the question means. Closed until he wants it; `only`: there is
// nothing to answer, so it is the whole form.
function AskFirst({ subject, state, only = false, onOpen }: { subject: Subject; state: QuestionRead; only?: boolean; onOpen?: (open: boolean) => void }) {
  const [open, setOpen] = useState(only)
  const [text, setText] = useState('')
  const toggle = (v: boolean) => { setOpen(v); onOpen?.(v) }
  const { sending, error, setError, send } = useSend(subject, state, () => { setText(''); if (!only) toggle(false) })
  const to = state.to!
  return (
    <>
      {state.messages.length > 0 && <div className="qa-said">{state.messages.slice(0, 3).map((m) => <Message key={m.id} m={m} asked={false} />)}</div>}
      {!open ? <button type="button" className="qa-link" onClick={() => toggle(true)}>{WORDS.ask(to)}</button> : (
        <form className="answer-form ca qa qa-ask" aria-label={WORDS.askLabel(to)} onSubmit={(e) => { e.preventDefault(); if (fits(text)) void send('ask', text.trim()) }}>
          <Words label={WORDS.askLabel(to)} value={text} disabled={sending} focus={!only} onChange={(v) => { setText(v); setError(null) }} />
          <p className="s qa-goes">{only ? WORDS.nothing : WORDS.askOpen}{' '}{WORDS.goes(to, subject.kind)}</p>
          <div className="btns">
            <button type="submit" className="copy ca-send" disabled={sending || !fits(text)}>{sending ? ANSWER.sending : WORDS.askSend}</button>
            {!only && <button type="button" className="qa-link" onClick={() => toggle(false)}>{WORDS.askClose}</button>}
          </div>
          {error && <p className="s" role="alert">{error}</p>}
        </form>
      )}
    </>
  )
}

// The same under a question with a D-code, whose answer has a form of its own.
export function AskAbout({ subject, code }: { subject: Subject; code: string }) {
  const { state } = useQuestion(questionPath(subject, code))
  return state ? <div className="qa-beside"><AskFirst subject={subject} state={state} /></div> : null
}

// A question in words, answered where it is shown: its choices, or a text box, who gets the answer, and the way to ask something first.
// `onLive`: whether the form stands here, so the line that says to reply in chat goes.
export default function QuestionAnswer({ subject, choices = [], onLive, onAnswered }: {
  subject: Subject; choices?: string[]; onLive?: (live: boolean) => void; onAnswered?: (said: string) => void
}) {
  const { state } = useQuestion(questionPath(subject))
  const [pick, setPick] = useState<number | 'other' | null>(null)
  const [text, setText] = useState('')
  const [done, setDone] = useState<QuestionMessage | null>(null)
  const [asking, setAsking] = useState(false)
  const name = useId()
  const { sending, error, setError, send } = useSend(subject, state, (m) => { setDone(m); onAnswered?.(sentWords(m)) })
  // Loading counts as here: the line that says to reply in chat never flashes up before the form.
  const live = state !== null || !!done
  useLayoutEffect(() => { onLive?.(live) }, [live, onLive])
  if (done) return <p className="s answer-done" role="status">{sentWords(done)}</p>
  if (!state) return null
  if (!state.answerable) return <AskFirst subject={subject} state={state} only />
  const options = state.choices.length ? state.choices : choices
  const typing = !options.length || pick === 'other'
  const answer = typing ? text.trim() : typeof pick === 'number' ? options[pick] : ''
  return (
    <>
      <form className="answer-form ca qa" aria-label={WORDS.formLabel} onSubmit={(e) => { e.preventDefault(); if (fits(answer)) void send('answer', answer) }}>
        {state.reason && <p className="ctx whole">{WORDS.stopped(state.reason)}</p>}
        {options.length > 0 && (
          <fieldset className="answer-options" disabled={sending}>
            <legend>{ANSWER.pickLegend}</legend>
            {[...options, null].map((o, i) => (
              <label key={i} className="answer-option">
                <input type="radio" name={name} checked={pick === (o === null ? 'other' : i)} onChange={() => { setPick(o === null ? 'other' : i); setError(null) }} />
                <span>{o ?? ANSWER.other}</span>
              </label>
            ))}
          </fieldset>
        )}
        {typing && <Words label={ANSWER.textLabel} value={text} disabled={sending} focus={options.length > 0} onChange={(v) => { setText(v); setError(null) }} />}
        <p className="s qa-goes"><Send aria-hidden="true" /><span>{WORDS.goes(state.to!, subject.kind)}</span></p>
        {!asking && (
          <div className="btns">
            <button type="submit" className="copy ca-send" disabled={sending || !fits(answer)}>{sending ? ANSWER.sending : ANSWER.send}</button>
          </div>
        )}
        {error && <p className="s" role="alert">{error}</p>}
      </form>
      <AskFirst subject={subject} state={state} onOpen={setAsking} />
    </>
  )
}
