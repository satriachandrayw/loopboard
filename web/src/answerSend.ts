// What every answer form shares: a send never waits forever, and a refusal's body is read safely.
import { ApiError } from './api'
import type { Decision } from './types'

// After this long the form says it failed and can be sent again (the server may still have saved it, and a second
// send then reads as already answered).
export const SEND_TIMEOUT_MS = 15000
export function withTimeout<T>(p: Promise<T>, ms: number): Promise<T> {
  let t: ReturnType<typeof setTimeout> | undefined
  const timeout = new Promise<never>((_, reject) => {
    t = setTimeout(() => reject(new Error('timeout')), ms)
  })
  return Promise.race([p, timeout]).finally(() => clearTimeout(t))
}

export function errorBody(e: unknown): { error?: unknown; detail?: unknown; decision?: Decision } {
  if (e instanceof ApiError && e.body && typeof e.body === 'object') return e.body as never
  return {}
}
