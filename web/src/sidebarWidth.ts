import { useCallback, useState } from 'react'

export const SIDEBAR_MIN = 200
export const SIDEBAR_MAX = 420
export const SIDEBAR_DEFAULT = 240
export const SIDEBAR_STEP = 16
export const SIDEBAR_KEY = 'loopboard.sidebarWidth'

export function clampSidebar(n: number): number {
  if (!Number.isFinite(n)) return SIDEBAR_DEFAULT
  return Math.min(SIDEBAR_MAX, Math.max(SIDEBAR_MIN, Math.round(n)))
}

export function readSidebarWidth(): number {
  try {
    const raw = localStorage.getItem(SIDEBAR_KEY)
    if (raw === null) return SIDEBAR_DEFAULT
    return clampSidebar(Number(raw))
  } catch {
    return SIDEBAR_DEFAULT
  }
}

function writeSidebarWidth(width: number): void {
  try {
    if (width === SIDEBAR_DEFAULT) localStorage.removeItem(SIDEBAR_KEY)
    else localStorage.setItem(SIDEBAR_KEY, String(width))
  } catch {
    // storage unavailable: the width still applies for this session
  }
}

export function useSidebarWidth() {
  const [width, setW] = useState(readSidebarWidth)
  const setWidth = useCallback((n: number) => {
    const w = clampSidebar(n)
    setW(w)
    writeSidebarWidth(w)
  }, [])
  const reset = useCallback(() => setWidth(SIDEBAR_DEFAULT), [setWidth])
  return { width, setWidth, reset }
}
