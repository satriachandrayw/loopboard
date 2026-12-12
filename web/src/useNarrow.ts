import { useEffect, useState } from 'react'

const NARROW = '(max-width: 640px)'

const mq = () => (typeof window.matchMedia === 'function' ? window.matchMedia(NARROW) : null)

// Phone layout: one board column at a time.
export function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(() => mq()?.matches ?? false)
  useEffect(() => {
    const m = mq()
    if (!m) return
    const h = () => setNarrow(m.matches)
    m.addEventListener?.('change', h)
    return () => m.removeEventListener?.('change', h)
  }, [])
  return narrow
}

const BOTTOM_NAV = '(max-width: 1279px)'

// Phones and tablets (the iPad mini in either orientation): the bottom bar replaces the sidebar below 1280 px.
export function useBottomNav(): boolean {
  const q = () => (typeof window.matchMedia === 'function' ? window.matchMedia(BOTTOM_NAV) : null)
  const [on, setOn] = useState(() => q()?.matches ?? false)
  useEffect(() => {
    const m = q()
    if (!m) return
    const h = () => setOn(m.matches)
    m.addEventListener?.('change', h)
    return () => m.removeEventListener?.('change', h)
  }, [])
  return on
}

const WIDE = '(min-width: 1100px)'

// Desktop split (Needs you list + detail) from 1100 px.
export function useWide(): boolean {
  const q = () => (typeof window.matchMedia === 'function' ? window.matchMedia(WIDE) : null)
  const [wide, setWide] = useState(() => q()?.matches ?? false)
  useEffect(() => {
    const m = q()
    if (!m) return
    const h = () => setWide(m.matches)
    m.addEventListener?.('change', h)
    return () => m.removeEventListener?.('change', h)
  }, [])
  return wide
}
