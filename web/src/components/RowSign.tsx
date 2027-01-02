import type { RowSign as Sign } from '../rowSign'

// One sign of where a task stands (rowSign.ts, GitHub issue #37): a flag (On you, Stalled, awaiting your
// confirmation) or the agent marker's dot and word (AgentMarker's look), never both.
export default function RowSign({ sign }: { sign: Sign | null }) {
  if (!sign) return null
  if (sign.look === 'marker') {
    return (
      <span className={`marker row-sign ${sign.tone ?? ''}`} title={sign.title} data-sign={sign.kind}>
        <span className="marker-dot" aria-hidden="true" />{sign.lead ? <><b>{sign.lead}</b>{sign.text.slice(sign.lead.length)}</> : sign.text}
      </span>
    )
  }
  return (
    <span className={`flag row-sign ${sign.look}`} title={sign.title} data-sign={sign.kind}>{sign.text}</span>
  )
}
