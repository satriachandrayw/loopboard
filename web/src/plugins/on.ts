// Which plugins the server has switched on (Worker var PLUGINS, `plugins` in /api/health; absent while none is).
import { createContext, useContext, useEffect, useState } from 'react'
import { apiGet } from '../api'
import { PLUGINS } from './index'
import type { Plugin } from './index'

// 'asking' until the first answer; 'unknown' when it could not be read (signed out, no network).
export type PluginsOn = Plugin[] | 'asking' | 'unknown'

export const PluginsContext = createContext<PluginsOn>([])

// The ones to show a way to: none until the server has named them.
export function usePlugins(): Plugin[] {
  const on = useContext(PluginsContext)
  return Array.isArray(on) ? on : []
}

// One read per page load. A failed one is tried again at the next page or when the tab comes back.
export function usePluginsOn(): PluginsOn {
  const [on, setOn] = useState<PluginsOn>('asking')
  const [tick, setTick] = useState(0)
  useEffect(() => {
    let live = true
    apiGet<{ plugins?: unknown }>('/api/health').then((h) => {
      const ids: unknown[] = Array.isArray(h?.plugins) ? h.plugins : []
      if (live) setOn(PLUGINS.filter((p) => ids.includes(p.id)))
    }).catch(() => { if (live) setOn('unknown') })
    return () => { live = false }
  }, [tick])
  useEffect(() => {
    if (on !== 'unknown') return
    const again = () => { if (document.visibilityState === 'visible') setTick((t) => t + 1) }
    window.addEventListener('hashchange', again)
    document.addEventListener('visibilitychange', again)
    return () => {
      window.removeEventListener('hashchange', again)
      document.removeEventListener('visibilitychange', again)
    }
  }, [on])
  return on
}
