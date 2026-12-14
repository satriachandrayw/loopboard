import { useId, useState } from 'react'
import { apiPost, ApiError, AuthError } from '../api'
import { fmtWib } from '../format'
import { useApi } from '../useApi'
import { QUEUE, TEXT_MAX, type SendKind } from '../runnerQueueCopy'
import type { RunnerMessage, TaskMessagesResponse } from '../types'

const STATE_CLASS: Record<RunnerMessage['state'], string> = { queued: 'st-todo', delivered: 'st-in_progress', acted: 'st-done' }

// One message's delivery line: what was sent, and when it was queued, delivered and acted on.
function MessageLine({ m }: { m: RunnerMessage }) {
  const steps: [string, number | null, string | null][] = [
    ['Queued', m.created_at, null], ['Delivered', m.delivered_at, m.delivered_evidence], ['Acted on', m.acted_at, m.acted_evidence],
  ]
  return (
    <li className="rq-msg">
      <div className="rq-top">
        <span className="rq-kind">
          {QUEUE.kind[m.kind] ?? m.kind}{m.decision_code ? ` ${m.decision_code}` : ''}{m.pr ? ` ${QUEUE.prName(m.pr)}` : ''}
        </span>
        <span className={`status ${STATE_CLASS[m.state]}`}>{QUEUE.state[m.state]}</span>
      </div>
      {m.text && <p className="rq-text">{m.text}</p>}
      {m.reply && (
        <section className="rq-reply" aria-label={QUEUE.replyHeading}>
          <h3 className="rq-reply-h">{QUEUE.replyHeading}</h3>
          <p className="rq-reply-text">{m.reply}</p>
        </section>
      )}
      <p className="rq-when">
        {steps.filter(([, at]) => at !== null).map(([word, at, ev]) => (
          <span key={word} title={ev ?? undefined}>{`${word} ${fmtWib(at!)}`}</span>
        ))}
      </p>
    </li>
  )
}

export default function RunnerQueue({ taskKey, onChanged }: { taskKey: string; onChanged?: () => void | Promise<void> }) {
  const k = encodeURIComponent(taskKey)
  const { data, load, setNeedsAuth } = useApi<TaskMessagesResponse>(`/api/tasks/${k}/messages`, 'Could not load the queue.')
  const [kind, setKind] = useState<SendKind | null>(null)
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const textId = `rq-text-${useId()}`
  const q = data && !Array.isArray(data) ? data : null
  if (!q || (!q.runner && !q.tracked_only && !q.review && q.messages.length === 0)) return null

  // An open PR waiting on the owner: Merge, Send back and Close first; the task's own actions when an agent owns it.
  // Ask to validate goes to whoever would get the task's messages: its agent, else the review's runner.
  const kinds: SendKind[] = q.review
    ? ['merge', 'send_back', 'close', 'validate', ...(q.runner ? (['revise', 'cancel'] as SendKind[]) : [])]
    : q.runner ? ['validate', 'send_back', 'revise', 'cancel'] : []
  const needsText = kind === 'send_back' || kind === 'revise'
  const ready = !!kind && !sending && (!needsText || text.trim().length > 0) && text.length <= TEXT_MAX

  const send = async () => {
    if (!kind || !ready) return
    setSending(true)
    try {
      await apiPost(`/api/tasks/${k}/messages`, text.trim() ? { kind, text: text.trim() } : { kind })
      setKind(null)
      setText('')
      setError(null)
      await load()
      await onChanged?.()
    } catch (e) {
      if (e instanceof AuthError) setNeedsAuth(true)
      else if (e instanceof ApiError && e.status === 403) setError(QUEUE.forbidden)
      else if (e instanceof ApiError && e.status === 409) {
        const why = (e.body as { detail?: string } | null)?.detail ?? ''
        setError(QUEUE.refused[why] ?? QUEUE.failed)
      } else setError(QUEUE.failed)
    } finally {
      setSending(false)
    }
  }

  return (
    <section className="td-sec runner-queue" aria-label={QUEUE.heading}>
      <h2 className="td-h">{QUEUE.heading}</h2>
      {q.review && (
        <p className="td-none">
          {q.review.url
            ? <a href={q.review.url} target="_blank" rel="noopener noreferrer">{QUEUE.reviewLink(q.review.pr)}</a>
            : QUEUE.reviewLink(q.review.pr).replace(' ↗', '')}{' '}
          {QUEUE.reviewGoesTo(q.review)}
        </p>
      )}
      {q.tracked_only && !q.review ? (
        <p className="td-none">
          {QUEUE.tracked}{' '}
          {q.source_url && <a href={q.source_url} target="_blank" rel="noopener noreferrer">{QUEUE.answerAt}</a>}
        </p>
      ) : q.runner && q.target && (
        <p className="td-none">{QUEUE.goesTo(q.runner, q.target)}</p>
      )}
      {kinds.length > 0 && q.can_send && (
        <form className="rq-form" aria-label={QUEUE.heading} onSubmit={(e) => { e.preventDefault(); void send() }}>
          <div className="btns" role="group" aria-label="What to send">
            {kinds.map((x) => (
              <button key={x} type="button" className={`btn${kind === x ? '' : ' g'}`} aria-pressed={kind === x}
                disabled={sending} onClick={() => { setKind(kind === x ? null : x); setError(null) }}>{QUEUE.kind[x]}</button>
            ))}
          </div>
          {kind && (
            <div className="answer-text">
              {kind === 'validate' && <p className="td-none">{QUEUE.validateHint}</p>}
              <label htmlFor={textId}>{QUEUE.textLabel[kind]}</label>
              <textarea id={textId} rows={3} maxLength={TEXT_MAX} value={text} disabled={sending}
                onChange={(e) => setText(e.target.value)} />
              <span className="answer-count">{`${text.length}/${TEXT_MAX}`}</span>
              <div className="btns">
                <button type="submit" className={`btn${kind === 'cancel' ? ' danger' : ''}`} disabled={!ready}>{QUEUE.send[kind]}</button>
              </div>
            </div>
          )}
          {error && <p className="error" role="alert">{error}</p>}
        </form>
      )}
      {q.messages.length > 0 ? (
        <ul className="rq-list">{q.messages.map((m) => <MessageLine key={m.id} m={m} />)}</ul>
      ) : kinds.length > 0 && <p className="td-none">{QUEUE.noMessages}</p>}
    </section>
  )
}
