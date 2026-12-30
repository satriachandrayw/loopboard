import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, apiGet, apiPatch, apiPost, AuthError } from './api'
import { announceChange } from './format'
import type { FilingSuggestions } from './types'

// Data and actions of the auto-filing UI (docs/design-auto-filing.md), shared by Inbox › Unfiled.

const EMPTY: FilingSuggestions = { items: [], tasks: [], questions: [], auto: [], proposals: [] }
function clean(body: unknown): FilingSuggestions {
  const b = (body && typeof body === 'object' && !Array.isArray(body) ? body : {}) as Partial<FilingSuggestions>
  return {
    items: Array.isArray(b.items) ? b.items : [],
    tasks: Array.isArray(b.tasks) ? b.tasks : [],
    questions: Array.isArray(b.questions) ? b.questions : [],
    auto: Array.isArray(b.auto) ? b.auto : [],
    proposals: Array.isArray(b.proposals) ? b.proposals : [],
  }
}

export function useFilingSuggestions(path: string, onAuth: () => void) {
  const [data, setData] = useState<FilingSuggestions>(EMPTY)
  const seq = useRef(0)
  const load = useCallback(async () => {
    const n = ++seq.current
    try {
      const body = await apiGet<unknown>(path)
      if (n === seq.current) setData(clean(body))
    } catch (e) {
      if (e instanceof AuthError) onAuth()
    }
  }, [path, onAuth])
  useEffect(() => { void load() }, [load])
  return { data, setData, load }
}

export type Act = (id: number, action: 'accept' | 'dismiss' | 'undo', what?: 'suggestions' | 'proposals') => Promise<boolean>

// The owner's word that a task fits no epic, which only a person says.
export function useFitsNone(onAuth: () => void, onError: (msg: string | null) => void): (taskKey: string) => Promise<boolean> {
  return useCallback(async (taskKey) => {
    onError(null)
    try {
      await apiPatch(`/api/tasks/${taskKey}`, { no_epic: true })
      announceChange()
      return true
    } catch (e) {
      if (e instanceof AuthError) onAuth()
      else onError(`Could not save that ${taskKey} fits no epic.`)
      return false
    }
  }, [onAuth, onError])
}

// One POST; a refusal is reported through onError with the API's own words.
export function useAct(onAuth: () => void, onError: (msg: string | null) => void): Act {
  return useCallback(async (id, action, what = 'suggestions') => {
    onError(null)
    try {
      await apiPost(`/api/filing-${what}/${id}/${action}`)
      announceChange()
      return true
    } catch (e) {
      if (e instanceof AuthError) onAuth()
      else {
        const detail = e instanceof ApiError && e.body && typeof e.body === 'object' && 'detail' in e.body
          ? String((e.body as { detail: unknown }).detail) : null
        onError(detail ? `Could not ${action}: ${detail}.` : `Could not ${action}.`)
      }
      return false
    }
  }, [onAuth, onError])
}
