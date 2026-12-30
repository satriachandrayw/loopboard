// The newest report of a plugin, kept fresh while its page is open (docs/plugins.md).
import { useCallback, useEffect, useRef, useState } from 'react'
import { apiGet, ApiError, AuthError } from '../api'
import { nowSeconds } from '../format'
import { useLiveRefresh } from '../liveRefresh'

export const PLUGIN_REFRESH_MS = 30_000
const CLOCK_MS = 15_000

export interface PluginReport<T> {
  made_at: number
  arrived_at: number
  old_after: number // seconds after made_at when the report is old
  report: T
  tasks: { source: string; id: string; key: string }[]
}

export type ReportState<T> = {
  state: 'loading' | 'signed_out' | 'off' | 'failed' | 'none' // none: no report has arrived yet
} | {
  state: 'shown'
  data: PluginReport<T>
  now: number // moves on while the page is open, also when nothing new can be read
  old: boolean
  stuck: boolean // the last read failed, so what shows is from before it
}

export function usePluginReport<T>(id: string): ReportState<T> & { reload: () => Promise<void> } {
  const [data, setData] = useState<PluginReport<T> | null>(null)
  const [state, setState] = useState<'loading' | 'signed_out' | 'off' | 'failed' | 'none' | 'shown'>('loading')
  const [now, setNow] = useState(nowSeconds)
  const live = useRef(true)
  const reload = useCallback(async () => {
    try {
      const d = await apiGet<PluginReport<T> | { report: null }>(`/api/plugins/${encodeURIComponent(id)}`)
      if (!live.current) return
      setNow(nowSeconds())
      setData(d.report === null ? null : d as PluginReport<T>)
      setState(d.report === null ? 'none' : 'shown')
    } catch (e) {
      if (!live.current) return
      setState(e instanceof AuthError ? 'signed_out' : e instanceof ApiError && e.status === 404 ? 'off' : 'failed')
    }
  }, [id])
  useEffect(() => {
    live.current = true
    void reload()
    return () => { live.current = false }
  }, [reload])
  useLiveRefresh(reload, true, PLUGIN_REFRESH_MS)
  // Apart from the read: a report must turn old by the clock also while a read hangs or fails.
  useEffect(() => {
    const tick = () => setNow(nowSeconds())
    const timer = window.setInterval(tick, CLOCK_MS)
    document.addEventListener('visibilitychange', tick)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [])
  if (data && (state === 'shown' || state === 'failed')) {
    return { state: 'shown', data, now, old: now - data.made_at >= data.old_after, stuck: state === 'failed', reload }
  }
  return { state: state === 'shown' ? 'loading' : state, reload }
}
