import {
  DECISION_EVIDENCE_LABEL, DECISION_PICK_LABEL, DECISION_STATUS_TEXT, DECISION_TARGET_LABEL, DECISION_VIA_LABEL,
} from '../decisionCopy'
import AnswerControls from './AnswerControls'
import DecisionContext from './DecisionContext'
import { formatAge, nowSeconds } from '../format'
import type { Decision } from '../types'

interface Props {
  decision: Decision
  compact?: boolean
}

// An option is picked when the pick is its text or its leading letter ("a" for "a) yes").
function isPicked(option: string, pick: string | null): boolean {
  if (!pick) return false
  return option === pick || option.toLowerCase().startsWith(`${pick.toLowerCase()})`)
}

// One decision, read-only: no control of any kind.
export default function DecisionRow({ decision: d, compact = false }: Props) {
  const now = nowSeconds()
  return (
    <div className={`decision-row${compact ? ' compact' : ''}`}>
      <div className="dh">
        <span className="key">{d.reply_code}</span>
        <span className={`status st-${d.status}`}>{DECISION_STATUS_TEXT[d.status] ?? d.status}</span>
      </div>
      <p className="goal">{d.question}</p>
      {/* An open decision always says what context it has (or that it has none); a closed one only when it has some. */}
      {!compact && (d.status === 'open' || d.context?.trim()) && <DecisionContext decision={d} />}
      {(d.options ?? []).length > 0 && (
        <ul className="options">
          {(d.options ?? []).map((o) => (
            <li key={o} className={isPicked(o, d.pick) ? 'picked' : undefined}>
              {isPicked(o, d.pick) ? `${DECISION_PICK_LABEL}: ${o}` : o}
            </li>
          ))}
        </ul>
      )}
      {!compact && d.status === 'open' && <AnswerControls code={d.reply_code} />}
      {d.pick && (d.options ?? []).length === 0 && <p className="s">{`${DECISION_PICK_LABEL}: ${d.pick}`}</p>}
      {d.answer && <p className="s answer">{d.answer}</p>}
      {(d.answered_via || d.answered_by) && (
        <p className="s">
          {[d.answered_by, d.answered_via ? `${DECISION_VIA_LABEL} ${d.answered_via}` : null].filter(Boolean).join(' · ')}
        </p>
      )}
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
