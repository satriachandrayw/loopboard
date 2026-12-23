import {
  ANSWER_DELIVERY, codeName, DECISION_EVIDENCE_LABEL, DECISION_STATUS_TEXT, DECISION_TARGET_LABEL, DECISION_VIA_LABEL,
} from '../decisionCopy'
import AnswerControls from './AnswerControls'
import AskedIn from './AskedIn'
import DecisionContext from './DecisionContext'
import DecisionOptions from './DecisionOptions'
import { fmtWib, formatAge, nowSeconds } from '../format'
import type { Decision } from '../types'

interface Props {
  decision: Decision
  compact?: boolean
}

// An answer given in Loopboard still owed to the agent that asked: delivered (and when), too late (its ask had
// closed) or waiting. Nothing for
// Telegram answers (forwarded at once), settled decisions, or a server that does not send delivered_at.
function deliveryLine(d: Decision): string | null {
  if (d.answered_via !== 'loopboard' || (d.status !== 'answered' && d.status !== 'picked_up')) return null
  if (d.delivered_at === undefined) return null
  if (d.delivered_at !== null) return ANSWER_DELIVERY.delivered(fmtWib(d.delivered_at))
  return d.too_late_at != null ? ANSWER_DELIVERY.tooLate : ANSWER_DELIVERY.waiting
}

// One decision, read-only: no control of any kind.
export default function DecisionRow({ decision: d, compact = false }: Props) {
  const now = nowSeconds()
  const delivery = deliveryLine(d)
  return (
    <div className={`decision-row${compact ? ' compact' : ''}`}>
      <div className="dh">
        <span className="key">{codeName(d.reply_code, d.answer_at)}</span>
        <span className={`status st-${d.status}`}>{DECISION_STATUS_TEXT[d.status] ?? d.status}</span>
      </div>
      <p className="goal">{d.question}</p>
      {/* An open decision always says what context it has (or that it has none); a closed one only when it has some. */}
      {!compact && (d.status === 'open' || d.context?.trim()) ? <DecisionContext decision={d} />
        : <AskedIn decision={d} className="s src-line" />}
      <DecisionOptions decision={d} />
      {!compact && d.status === 'open' && <AnswerControls code={d.reply_code} choices={false} />}
      {d.answer && <p className="s answer">{d.answer}</p>}
      {(d.answered_via || d.answered_by) && (
        <p className="s">
          {[d.answered_by, d.answered_via ? `${DECISION_VIA_LABEL} ${d.answered_via}` : null].filter(Boolean).join(' · ')}
        </p>
      )}
      {delivery && <p className={`s delivery${d.delivered_at == null ? ' waiting' : ''}`}>{delivery}</p>}
      {d.target && <p className="s">{`${DECISION_TARGET_LABEL}: ${d.target}`}</p>}
      {d.outcome_evidence && <p className="s">{`${DECISION_EVIDENCE_LABEL}: ${d.outcome_evidence}`}</p>}
      {d.link_note && <p className="s note">{d.link_note}</p>}
      {!compact && d.trail && d.trail.length > 0 && (
        <ol className="trail">
          {d.trail.map((t, i) => (
            <li key={`${t.at}-${i}`} className="log">
              {t.actor && <b>{t.actor}</b>}
              <span>{` ${t.kind.replaceAll('_', ' ')} · `}</span>
              <time dateTime={new Date(t.at * 1000).toISOString()}>{formatAge(now - t.at)}</time>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}
