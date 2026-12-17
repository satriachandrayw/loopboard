import { useLayoutEffect, useState } from 'react'

// A page goes two columns when its own width (not the viewport's) reaches this (design § Wide layout).
export const WIDE_PX = 840

// Whether the page's own box is wide enough for two columns: measured on the root, so the Needs you split pane and
// the app sidebar count. Before the first measure (and in tests, which have no ResizeObserver) the viewport decides.
export function useWideRoot(root: HTMLElement | null): boolean {
  const [wide, setWide] = useState(() => (typeof window.matchMedia === 'function'
    ? window.matchMedia(`(min-width: ${WIDE_PX}px)`).matches : (window.innerWidth || 1024) >= WIDE_PX))
  useLayoutEffect(() => {
    if (!root || typeof ResizeObserver === 'undefined') return
    const set = (w: number) => setWide(w >= WIDE_PX)
    set(root.getBoundingClientRect().width)
    const ro = new ResizeObserver((entries) => set(entries[0].contentRect.width))
    ro.observe(root)
    return () => ro.disconnect()
  }, [root])
  return wide
}
