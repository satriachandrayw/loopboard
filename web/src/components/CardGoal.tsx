import { useEffect, useRef, useState } from 'react'
import type { MouseEvent, PointerEvent } from 'react'

// How long a finger rests on the goal before it opens, and how far it may drift (a scroll) first.
const HOLD_MS = 500
const DRIFT_PX = 8

// A board card's goal: up to 3 lines (the CSS clamp), the whole goal as the hover tooltip, and on a
// touch screen a long press opens (or folds) the whole goal in place without opening the card.
export default function CardGoal({ goal }: { goal: string }) {
  const [open, setOpen] = useState(false)
  const timer = useRef<number | undefined>(undefined)
  const start = useRef<{ x: number; y: number } | null>(null)
  const held = useRef(false)
  const stop = () => {
    window.clearTimeout(timer.current)
    timer.current = undefined
    start.current = null
  }
  useEffect(() => stop, [])

  const down = (e: PointerEvent) => {
    if (e.pointerType === 'mouse') return  // a mouse has the tooltip
    stop()
    held.current = false
    start.current = { x: e.clientX, y: e.clientY }
    timer.current = window.setTimeout(() => {
      held.current = true
      setOpen((o) => !o)
      stop()
    }, HOLD_MS)
  }
  const move = (e: PointerEvent) => {
    const s = start.current
    if (s && Math.hypot(e.clientX - s.x, e.clientY - s.y) > DRIFT_PX) stop()
  }
  // The click that ends a long press belongs to the goal, not the card behind it.
  const click = (e: MouseEvent) => {
    if (!held.current) return
    held.current = false
    e.preventDefault()
    e.stopPropagation()
  }
  return (
    <p className={`goal${open ? ' open' : ''}`} title={goal} onPointerDown={down} onPointerMove={move}
      onPointerUp={stop} onPointerCancel={stop} onPointerLeave={stop} onClick={click}
      onContextMenu={(e) => { if (held.current || timer.current !== undefined) e.preventDefault() }}>
      {goal}
    </p>
  )
}
