import { useState } from 'react'
import { Send } from 'lucide-react'
import { apiPost, ApiError, AuthError } from '../api'
import { continueWaiting } from '../nudge'
import { NUDGE, QUEUE, TEXT_MAX } from '../runnerQueueCopy'
import type { TaskMessagesResponse } from '../types'

// The nudge's note (design F § The nudge), opened in place by the actions panel's Nudge (loopboard#55): a text box,
// Send and one hint line. A send queues one runner-queue `comment`; a refusal replaces the hint, and the text stays
// to try again. Ask for revision is this note too (what should change goes in the text), and so is Send back on a
// task with no PR waiting on him. A note nothing would carry is never opened: the panel shows Nudge disabled with
// why instead (taskActions.ts).
// The bump box (issue #30): `offerContinue` (a stalled task) opens the box filled with the Continue note, its button
// reading Continue; while one still waits to be delivered the button reads Queued and is disabled, and a typed note
// still sends. `missing` (issue #36): the task waits for his Confirm done, so the box asks what is missing.
export default function NudgeForm({ taskKey, q, agent, hint, offerContinue = false, missing = false, onSent, onAuth }: {
  taskKey: string
  q: TaskMessagesResponse
  agent: string
  hint: string | null
  offerContinue?: boolean
  missing?: boolean
  onSent: () => Promise<void>
  onAuth: () => void
}) {
  const k = encodeURIComponent(taskKey)
  const waiting = offerContinue && continueWaiting(q)
  const [text, setText] = useState(offerContinue && !waiting ? NUDGE.continueNote : '')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const typed = text.trim().length > 0 && text.trim() !== NUDGE.continueNote
  const held = waiting && !typed // the Continue already queued: only a note of his own goes now
  const ready = !held && !sending && text.trim().length > 0 && text.length <= TEXT_MAX
  const runner = q.unlinked ? NUDGE.unlinkedRunner : q.note ? QUEUE.runner[q.note.runner] : q.runner ? (QUEUE.runner[q.runner] ?? q.runner) : agent
  const label = held ? NUDGE.queuedFor(runner) : offerContinue && !typed && text.trim() ? NUDGE.continue : NUDGE.send
  const title = NUDGE.heading(agent)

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

  return (
    <form className="nudge-form ta-form" aria-label={title} onSubmit={(e) => { e.preventDefault(); void send() }}>
      <div className="nudge-row">
        <textarea className="nudge-text" aria-label={title} rows={2} maxLength={TEXT_MAX} value={text}
          placeholder={missing ? NUDGE.placeholderMissing(agent) : NUDGE.placeholder}
          disabled={sending}
          onChange={(e) => { setText(e.target.value); setError(null) }} />
        <button type="submit" className={`btn nudge-send${held ? ' nudge-wait' : ''}`} disabled={!ready}>
          <Send aria-hidden="true" />{label}
        </button>
      </div>
      {error ? <p className="nudge-hint nudge-refused" role="alert">{error}</p>
        : hint && <p className={`nudge-hint${q.note ? ' nudge-says' : ''}`}>{hint}</p>}
    </form>
  )
}
