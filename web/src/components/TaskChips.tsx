import type { CSSProperties } from 'react'
import { labelColor } from '../labelColor'

// `DEMO-E1` shows as `E1`: the epic title next to it carries the rest.
export function shortEpicKey(key: string): string {
  const i = key.lastIndexOf('-')
  return i < 0 ? key : key.slice(i + 1)
}

// The epic chip shared by the board card and the task page. `color` is the project badge colour.
export function EpicChip({ epicKey, title, color }: { epicKey: string; title: string; color: string }) {
  return (
    <span className="echip" style={{ '--pb': color } as CSSProperties}>
      <span className="ekey">{shortEpicKey(epicKey)}</span>
      <span className="etitle">{title}</span>
    </span>
  )
}

// Soft label pills; `max` shows that many, then `+N`. No `max` shows them all.
export function LabelPills({ labels, max }: { labels: string[]; max?: number }) {
  const shown = max == null ? labels : labels.slice(0, max)
  const more = labels.length - shown.length
  return (
    <>
      {shown.map((name) => (
        <span key={name} className="lbl-soft" style={{ '--lbl': labelColor(name) } as CSSProperties}>{name}</span>
      ))}
      {more > 0 && <span className="lbl-soft more">{`+${more}`}</span>}
    </>
  )
}
