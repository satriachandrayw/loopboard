import { useState } from 'react'
import { Send } from 'lucide-react'
import { apiPost, ApiError, AuthError } from '../api'
import { NUDGE, QUEUE, TEXT_MAX } from '../runnerQueueCopy'
import type { TaskMessagesResponse } from '../types'
import Panel from './Panel'

// The nudge box (design F § The nudge): one panel headed `NUDGE <AGENT>`, a text box and Send, and one hint line.
// Under an open question the box is one line high (`compact`); without one it takes the question's place, three lines
// high. A send queues one runner-queue `comment`; a refusal replaces the hint, and the text stays to try again.
// A task tracked only shows the box disabled, with the refusal and its source link in the hint's place.
export default function NudgeBox({ taskKey, q, agent, hint, compact, onSent, onAuth }: {
  taskKey: string
  q: TaskMessagesResponse
  agent: string
  hint: string
  compact: boolean
  onSent: () => Promise<void>
  onAuth: () => void
}) {
  const k = encodeURIComponent(taskKey)
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const closed = q.tracked_only && !q.runner
  const ready = !closed && !sending && text.trim().length > 0 && text.length <= TEXT_MAX

  const send = async () => {
    if (!ready) return
    setSending(true)
    try {
      await apiPost(`/api/tasks/${k}/messages`, { kind: 'comment', text: text.trim() })
      setText('')
      setError(null)
      await onSent()
    } catch (e) {
      if (e instanceof AuthError) onAuth()
      else if (e instanceof ApiError && e.status === 403) setError(QUEUE.forbidden)
      else if (e instanceof ApiError && e.status === 409) {
        const why = (e.body as { detail?: string } | null)?.detail ?? ''
        setError(QUEUE.refused[why] ?? QUEUE.failed)
      } else setError(QUEUE.failed)
    } finally {
      setSending(false)
    }
  }

  const title = NUDGE.heading(agent)
  return (
    <Panel title={title} className={`nudge${compact ? ' nudge-one' : ''}`}>
      <form className="panel-body nudge-form" aria-label={title} onSubmit={(e) => { e.preventDefault(); void send() }}>
        <div className="nudge-row">
          <textarea className="nudge-text" aria-label={title} rows={compact ? 1 : 3} maxLength={TEXT_MAX} value={text}
            placeholder={compact ? NUDGE.placeholderOne(agent) : NUDGE.placeholder} disabled={closed || sending}
            onChange={(e) => { setText(e.target.value); setError(null) }}
            onKeyDown={(e) => {
              // A one-line box sends on Enter; Shift+Enter (and the large box) keeps the new line.
              if (compact && e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void send() }
            }} />
          <button type="submit" className="btn nudge-send" disabled={!ready}><Send aria-hidden="true" />{NUDGE.send}</button>
        </div>
        {closed ? (
          <p className="nudge-hint" role="alert">
            {QUEUE.refused.tracked_only}{' '}
            {q.source_url && <a href={q.source_url} target="_blank" rel="noopener noreferrer">{QUEUE.answerAt}</a>}
          </p>
        ) : error ? (
          <p className="nudge-hint nudge-refused" role="alert">{error}</p>
        ) : (
          <p className="nudge-hint">{hint}</p>
        )}
      </form>
    </Panel>
  )
}
