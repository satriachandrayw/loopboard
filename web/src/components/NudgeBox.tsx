import { useState } from 'react'
import { Send } from 'lucide-react'
import { apiPost, ApiError, AuthError } from '../api'
import { sourceLine } from '../bump'
import { continueWaiting, nudgeClosed } from '../nudge'
import { NUDGE, QUEUE, TEXT_MAX } from '../runnerQueueCopy'
import type { TaskMessagesResponse } from '../types'
import Panel from './Panel'

// The nudge box (design F § The nudge): one panel headed `NUDGE <AGENT>`, a text box and Send, and one hint line.
// Under an open question the box is one line high (`compact`); without one it takes the question's place, three lines
// high. A send queues one runner-queue `comment`; a refusal replaces the hint, and the text stays to try again.
// A task tracked only shows the box disabled, with the refusal and its source link in the hint's place.
// The bump box (issue #30): `offerContinue` (a stalled task) opens the box filled with the Continue note, its button
// reading Continue; while one still waits to be delivered the button reads Queued and is disabled, and a typed note
// still sends. An agent no runner reaches shows the box disabled with why, and where its work stands at its source.
// `missing` (issue #36): the task waits for his Confirm done, so the box asks what is missing.
export default function NudgeBox({ taskKey, q, agent, hint, compact, offerContinue = false, missing = false, onSent,
  onAuth }: {
  taskKey: string
  q: TaskMessagesResponse
  agent: string
  hint: string
  compact: boolean
  offerContinue?: boolean
  missing?: boolean
  onSent: () => Promise<void>
  onAuth: () => void
}) {
  const k = encodeURIComponent(taskKey)
  const closed = nudgeClosed(q)
  const offer = offerContinue && !closed
  const waiting = offer && continueWaiting(q)
  const [text, setText] = useState(offer && !waiting ? NUDGE.continueNote : '')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const typed = text.trim().length > 0 && text.trim() !== NUDGE.continueNote
  const held = waiting && !typed // the Continue already queued: only a note of his own goes now
  const ready = !closed && !held && !sending && text.trim().length > 0 && text.length <= TEXT_MAX
  const runner = q.runner ? (QUEUE.runner[q.runner] ?? q.runner) : agent
  const label = held ? NUDGE.queuedFor(runner) : offer && !typed && text.trim() ? NUDGE.continue : NUDGE.send
  // A task that names no agent (issue #36) has no agent's record to look up: its why stands alone.
  const noAgent = q.no_runner === 'no_agent'
  const source = closed && !noAgent ? sourceLine(q) : null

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
  // Why the box is disabled (bump box on): an agent that works in Paperclip, or one no runner takes. A tracked-only
  // task that waits on no agent keeps the old words; switched off, the whole hint is the one before the bump.
  const bumped = closed && (source !== null || noAgent)
  const why = noAgent ? NUDGE.noAgent : q.no_runner === 'unknown' ? NUDGE.unknown(agent)
    : q.no_runner === 'paperclip' || q.agent ? NUDGE.paperclip(agent) : QUEUE.refused.tracked_only
  const link = q.no_runner === 'unknown' || noAgent ? null : q.no_runner || q.agent ? NUDGE.atSource : QUEUE.answerAt
  return (
    <Panel title={title} className={`nudge${compact ? ' nudge-one' : ''}`}>
      <form className="panel-body nudge-form" aria-label={title} onSubmit={(e) => { e.preventDefault(); void send() }}>
        <div className="nudge-row">
          <textarea className="nudge-text" aria-label={title} rows={compact ? 1 : 3} maxLength={TEXT_MAX} value={text}
            placeholder={noAgent ? NUDGE.noAgentPlaceholder : missing ? NUDGE.placeholderMissing(agent)
              : compact ? NUDGE.placeholderOne(agent) : NUDGE.placeholder}
            disabled={closed || sending}
            onChange={(e) => { setText(e.target.value); setError(null) }}
            onKeyDown={(e) => {
              // A one-line box sends on Enter; Shift+Enter (and the large box) keeps the new line.
              if (compact && e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void send() }
            }} />
          <button type="submit" className={`btn nudge-send${held ? ' nudge-wait' : ''}`} disabled={!ready}>
            <Send aria-hidden="true" />{label}
          </button>
        </div>
        {bumped ? (
          <>
            <p className="nudge-hint" role="alert">
              {why}
              {link && q.source_url && <>{' '}<a href={q.source_url} target="_blank" rel="noopener noreferrer">{link}</a></>}
            </p>
            {source !== null && <p className="nudge-hint nudge-source">{source}</p>}
          </>
        ) : closed ? (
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
