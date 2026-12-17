import type { PrBar as Bar } from '../brief'

// The PR bar: one 8 px segment per listed PR in its tag's colour, and the count on the right.
export default function PrBar({ bar }: { bar: Bar }) {
  return (
    <div className="prbar">
      <span className="prbar-track" role="img" aria-label={bar.label}>
        {bar.segments.map((s, i) => <span key={i} className={`prseg tone-${s}`} />)}
      </span>
      <span className="prbar-label">{bar.label}</span>
    </div>
  )
}
