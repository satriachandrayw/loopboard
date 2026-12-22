import type { PrTone } from '../brief'

// More pull requests than this share one segment per state, sized by its count, so the bar stays readable.
const MAX_SEGMENTS = 12

// The small PR bar of a board card and a Needs you strip (design F); its count is written beside it, so it is only a
// picture. No segments: an empty track.
export default function MiniPrBar({ segments }: { segments: PrTone[] }) {
  const tones = [...new Set(segments)]
  const parts = segments.length > MAX_SEGMENTS
    ? tones.map((t) => ({ t, n: segments.filter((s) => s === t).length }))
    : segments.map((t) => ({ t, n: 1 }))
  return (
    <span className="mini-bar" aria-hidden="true">
      {parts.length ? parts.map((p, i) => <i key={i} className={`prseg tone-${p.t}`} style={{ flexGrow: p.n }} />)
        : <i className="mini-none" />}
    </span>
  )
}
