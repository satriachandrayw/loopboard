import { useEffect, useState } from 'react'
import { apiGet } from './api'

let cached: Promise<boolean> | null = null

// One /api/health read per page load: true only when the server says this caller may answer.
export function answerEnabled(): Promise<boolean> {
  if (!cached) {
    cached = apiGet<{ answer_enabled?: unknown }>('/api/health')
      .then((h) => h.answer_enabled === true)
      .catch(() => {
        cached = null // a failed read retries on the next call
        return false
      })
  }
  return cached
}

export function resetAnswerFlag(): void {
  cached = null
}

export const useAnswerOn = (): boolean => useAnswerKnown() === true

// The same, null until the server has said so.
export function useAnswerKnown(): boolean | null {
  const [on, setOn] = useState<boolean | null>(null)
  useEffect(() => {
    let cancelled = false
    void answerEnabled().then((v) => {
      if (!cancelled) setOn(v)
    })
    return () => {
      cancelled = true
    }
  }, [])
  return on
}
