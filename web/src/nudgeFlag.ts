import { useEffect, useState } from 'react'
import { apiGet } from './api'

let cached: Promise<boolean> | null = null

// One /api/health read per page load: true only while the Worker switch NUDGE_ENABLED is on (the response carries
// `nudge_enabled: true` only then; switched off, the key is absent).
export function nudgeEnabled(): Promise<boolean> {
  if (!cached) {
    cached = apiGet<{ nudge_enabled?: unknown }>('/api/health')
      .then((h) => h?.nudge_enabled === true)
      .catch(() => {
        cached = null // a failed read retries on the next call
        return false
      })
  }
  return cached
}

export function resetNudgeFlag(): void {
  cached = null
}

// `on` false makes no read: a page that could not send a nudge anyway does not ask.
export function useNudgeOn(on = true): boolean {
  const [enabled, setEnabled] = useState(false)
  useEffect(() => {
    if (!on) return
    let cancelled = false
    void nudgeEnabled().then((v) => {
      if (!cancelled) setEnabled(v)
    })
    return () => {
      cancelled = true
    }
  }, [on])
  return on && enabled
}
