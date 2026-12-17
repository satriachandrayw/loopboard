import { Check, CircleDashed, ExternalLink, Minus } from 'lucide-react'
import { EVIDENCE_RULE_NAME, EVIDENCE_RULES, evidenceLabel } from '../evidence'
import { type NoteConfig, obsidianHref } from '../noteLinks'
import type { DocLink, TaskEvidence } from '../types'

interface Row { rule: string; state: 'ok' | 'missing' | 'exempt'; text: string; from?: string }

// The task's evidence at its stage: one row per rule that applies, in rule order. An ok row names what
// satisfies it, a missing row says what is missing, an exempt row says why it is skipped. Muted, never amber.
// An ok row whose ref is one of `docs`' wiki notes gets an Obsidian link next to its path when `cfg` names a vault.
export default function EvidenceBlock({ evidence, docs = [], cfg = null }: {
  evidence: TaskEvidence | null | undefined; docs?: DocLink[]; cfg?: NoteConfig | null
}) {
  if (!evidence) return null
  const notes = new Set(docs.filter((d) => d.kind === 'note').map((d) => d.ref))
  const noteHref = (r: Row) => (r.state === 'ok' && notes.has(r.text) ? obsidianHref(r.text, cfg) : null)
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
      {rows.map((r) => {
        const href = noteHref(r)
        return (
        <li key={r.rule} className={`ev-row ${r.state}`} data-rule={r.rule}>
          <span className="ev-icon" aria-hidden="true">
            {r.state === 'ok' ? <Check /> : r.state === 'missing' ? <CircleDashed /> : <Minus />}
          </span>
          <span className="ev-text">
            {r.state === 'ok' && <span className="ev-rule">{`${EVIDENCE_RULE_NAME[r.rule] ?? r.rule} `}</span>}
            <span className="ev-ref">{r.text}</span>
            {href && (
              <a className="ev-open" href={href} aria-label={`Open ${r.text} in Obsidian`} title="Open in Obsidian">
                <ExternalLink aria-hidden="true" />
              </a>
            )}
            {r.from === 'epic' && <span className="ev-from">{' · from the epic'}</span>}
          </span>
        </li>
        )
      })}
    </ul>
  )
}
