// Pages that pick up what happens without a reload (GitHub issue #35).
import { useCallback, useEffect, useLayoutEffect, useRef } from 'react'
import type { ActivityRow, TaskDetailResponse, TaskMessagesResponse } from './types'

// How often an open task page that is waiting on something re-reads itself (the task, then its queue): two reads
// every 20 s, only while the tab is visible and the task is live (liveTask). A decision reaches the board within
// about a minute, so 20 s more keeps the whole path near a minute without a request storm.
export const LIVE_REFRESH_MS = 20_000

// Re-runs `refresh` when the tab becomes visible again, and every `everyMs` while `active` and the tab is
// visible. A run never overlaps the one before it. Nothing runs while the tab is hidden, and the timer stops when
// `active` turns false or the page unmounts.
export function useLiveRefresh(refresh: () => Promise<unknown> | void, active = false, everyMs = LIVE_REFRESH_MS) {
  const fn = useRef(refresh)
  useLayoutEffect(() => { fn.current = refresh })
  const running = useRef(false)
  const run = useCallback(async () => {
    if (running.current || document.visibilityState === 'hidden') return
    running.current = true
    try {
      await fn.current()
    } finally {
      running.current = false
    }
  }, [])
  useEffect(() => {
    const onShow = () => { if (document.visibilityState === 'visible') void run() }
    document.addEventListener('visibilitychange', onShow)
    return () => document.removeEventListener('visibilitychange', onShow)
  }, [run])
  useEffect(() => {
    if (!active) return
    const id = window.setInterval(() => void run(), everyMs)
    return () => window.clearInterval(id)
  }, [active, everyMs, run])
}

const CLOSED = new Set(['done', 'canceled'])

// A task page keeps re-reading while something can still change on it by itself: the open task waits on an agent,
// a message to its runner is still on the way (queued or delivered, not yet acted on), or a decision is open on it.
export function liveTask(t: TaskDetailResponse | null, q: TaskMessagesResponse | null): boolean {
  if (!t || CLOSED.has(t.status)) return false
  if (t.waiting_on?.startsWith('agent:')) return true
  if (q?.messages?.some((m) => m.state !== 'acted' && m.state !== 'not_sent')) return true
  return !!t.decision_ask || !!t.ask?.reply_code
}

const key = (r: ActivityRow) => `${r.type}${r.id}`

// The earlier rows to keep after a quiet re-read: rows that fell off the new first page (newer rows pushed them
// down) join the loaded earlier rows, so nothing already on screen disappears and the next page starts after them.
// With no earlier page loaded, nothing is kept: the first page is all the page shows.
export function keepShown(oldPage: ActivityRow[], newPage: ActivityRow[], earlier: ActivityRow[]): ActivityRow[] {
  if (!earlier.length) return earlier
  const fresh = new Set(newPage.map(key))
  const dropped = oldPage.filter((r) => !fresh.has(key(r)))
  if (!dropped.length) return earlier
  const seen = new Set(dropped.map(key))
  return [...dropped, ...earlier.filter((r) => !seen.has(key(r)))]
}
