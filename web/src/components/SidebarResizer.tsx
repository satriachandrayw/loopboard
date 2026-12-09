import { useRef } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { SIDEBAR_MAX, SIDEBAR_MIN, SIDEBAR_STEP } from '../sidebarWidth'

interface Props {
  width: number
  onChange: (width: number) => void
  onReset: () => void
}

// Drag handle on the right edge of the sidebar. Pointer drag, arrow keys, Home/End, double-click to reset.
export default function SidebarResizer({ width, onChange, onReset }: Props) {
  const drag = useRef<{ x: number; w: number } | null>(null)

  function onPointerDown(e: PointerEvent<HTMLDivElement>) {
    drag.current = { x: e.clientX, w: width }
    e.currentTarget.setPointerCapture?.(e.pointerId)
    e.preventDefault()
  }
  function onPointerMove(e: PointerEvent<HTMLDivElement>) {
    if (drag.current) onChange(drag.current.w + e.clientX - drag.current.x)
  }
  function onPointerUp(e: PointerEvent<HTMLDivElement>) {
    drag.current = null
    if (e.currentTarget.hasPointerCapture?.(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId)
  }
  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    let next: number | null = null
    if (e.key === 'ArrowLeft') next = width - SIDEBAR_STEP
    else if (e.key === 'ArrowRight') next = width + SIDEBAR_STEP
    else if (e.key === 'Home') next = SIDEBAR_MIN
    else if (e.key === 'End') next = SIDEBAR_MAX
    if (next === null) return
    e.preventDefault()
    onChange(next)
  }

  return (
    <div
      className="side-resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize sidebar"
      aria-valuenow={width}
      aria-valuemin={SIDEBAR_MIN}
      aria-valuemax={SIDEBAR_MAX}
      tabIndex={0}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onKeyDown={onKeyDown}
      onDoubleClick={onReset}
    />
  )
}
