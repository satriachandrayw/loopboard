import { useEffect, useState } from 'react'
import { apiGet } from './api'

interface Flags { nudge: boolean; bump: boolean }
let cached: Promise<Flags> | null = null

// One /api/health read per page load for both Worker switches: NUDGE_ENABLED (`nudge_enabled: true`) and the bump
// box's BUMP_AGENTS (`bump_enabled: true`). Switched off, each key is absent.
function flags(): Promise<Flags> {
  if (!cached) {
    cached = apiGet<{ nudge_enabled?: unknown; bump_enabled?: unknown }>('/api/health')
      .then((h) => ({ nudge: h?.nudge_enabled === true, bump: h?.bump_enabled === true }))
      .catch(() => {
        cached = null // a failed read retries on the next call
        return { nudge: false, bump: false }
      })
  }
  return cached
}

export function nudgeEnabled(): Promise<boolean> {
  return flags().then((f) => f.nudge)
}

// The bump box (issue #30): the nudge box on every open task that waits on an agent, record or not.
export function bumpEnabled(): Promise<boolean> {
  return flags().then((f) => f.bump)
}

export function resetNudgeFlag(): void {
  cached = null
}

function useFlag(read: () => Promise<boolean>, on: boolean): boolean {
  const [enabled, setEnabled] = useState(false)
  useEffect(() => {
    if (!on) return
    let cancelled = false
    void read().then((v) => {
      if (!cancelled) setEnabled(v)
    })
    return () => {
      cancelled = true
    }
  }, [on, read])
  return on && enabled
}

// `on` false makes no read: a page that could not send a nudge anyway does not ask.
// Whether the switches' read has answered (or failed) for what the page reads them for now (`key`; null reads
// nothing): the task page's actions wait for it, so they never show a reason from a switch still on its way. A new
// key (the queue arrived and may send, so the nudge switch is read too) waits again (loopboard#55).
export function useFlagsSettled(key: string | null): boolean {
  const [done, setDone] = useState<string | null>(null)
  useEffect(() => {
    if (key === null) return
    let cancelled = false
    void flags().then(() => {
      if (!cancelled) setDone(key)
    })
    return () => {
      cancelled = true
    }
  }, [key])
  return key === null || done === key
}

export const useNudgeOn = (on = true): boolean => useFlag(nudgeEnabled, on)
export const useBumpOn = (on = true): boolean => useFlag(bumpEnabled, on)
