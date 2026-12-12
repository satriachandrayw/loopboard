import { Check, CircleDashed, Minus } from 'lucide-react'
import { EVIDENCE_RULE_NAME, EVIDENCE_RULES, evidenceLabel } from '../evidence'
import type { TaskEvidence } from '../types'

interface Row { rule: string; state: 'ok' | 'missing' | 'exempt'; text: string; from?: string }

// The task's evidence at its stage: one row per rule that applies, in rule order. An ok row names what
// satisfies it, a missing row says what is missing, an exempt row says why it is skipped. Muted, never amber.
export default function EvidenceBlock({ evidence }: { evidence: TaskEvidence | null | undefined }) {
  if (!evidence) return null
  const rows: Row[] = [
    ...evidence.checks.map((c): Row => (c.ok
      ? { rule: c.rule, state: 'ok', text: c.ref ?? '', from: c.from }
      : { rule: c.rule, state: 'missing', text: evidenceLabel(c.rule) })),
    ...evidence.exempt.map((x): Row => ({ rule: x.rule, state: 'exempt', text: evidenceLabel(x.why) })),
  ]
  const at = (r: string) => (EVIDENCE_RULES.indexOf(r) + 1 || 99)
  rows.sort((a, b) => at(a.rule) - at(b.rule))
  return (
    <ul className="evidence" aria-label="Evidence">
      {rows.map((r) => (
        <li key={r.rule} className={`ev-row ${r.state}`} data-rule={r.rule}>
          <span className="ev-icon" aria-hidden="true">
            {r.state === 'ok' ? <Check /> : r.state === 'missing' ? <CircleDashed /> : <Minus />}
          </span>
          <span className="ev-text">
            {r.state === 'ok' && <span className="ev-rule">{`${EVIDENCE_RULE_NAME[r.rule] ?? r.rule} `}</span>}
            <span className="ev-ref">{r.text}</span>
            {r.from === 'epic' && <span className="ev-from">{' · from the epic'}</span>}
          </span>
        </li>
      ))}
    </ul>
  )
}
