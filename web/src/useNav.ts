import { useCallback, useEffect, useState } from 'react'
import { apiGet } from './api'
import { isOpenItem, nowSeconds, REFRESH_EVENT, UNFILED_WINDOW } from './format'
import { useLiveRefresh } from './liveRefresh'
import { SOURCES_REFRESH_MS } from './sources'
import type { BoardResponse, EvidenceResponse, FormatResponse, NeedsYouPage, NeedsYouRow, Project, Source, StalledRow, UnfiledRow } from './types'

export interface NavEpic { key: string; title: string; column: string }
export interface NavProject {
  key: string
  name: string
  open: number // board cards in todo, in_progress, review
  parked: number // board cards in backlog
  done: number // board cards in done (the board hides Done older than 7 days)
  epics: NavEpic[] // open epics in board order, then parked, then done
}
export interface Nav {
  needs: number | null // /api/needs-you rows with ask_kind !== 'later'
  unfiled: number | null // /api/unfiled rows that are open and active within 14 days
  inbox: number | null // needs + unfiled; null when either is null
  evidence: number | null // /api/evidence rows (its own Inbox tab count; not in `inbox`)
  format: number | null // /api/format rows (its own Inbox tab count; not in `inbox`)
  stalled: number | null // /api/stalled rows, without the untouched ones
  projects: NavProject[] | null
  sources: Source[] // /api/sources; empty until read, and when the read failed
}

const OPEN = ['todo', 'in_progress', 'review']
const EMPTY: Omit<Nav, 'sources'> = { needs: null, unfiled: null, inbox: null, evidence: null, format: null, stalled: null, projects: null }

// One read; any failure (auth, network, a non-list body) is null, so only what it feeds is hidden.
async function read<T>(path: string): Promise<T | null> {
  try {
    const v = await apiGet<T>(path)
    return v ?? null
  } catch {
    return null
  }
}

const rows = <T,>(v: T[] | null): T[] | null => (Array.isArray(v) ? v : null)

function buildProjects(projects: Project[] | null, board: BoardResponse | null): NavProject[] | null {
  if (!projects || !board || !Array.isArray(board.columns)) return null
  const by = new Map<string, NavProject>(
    projects.map((p) => [p.key, { key: p.key, name: p.name, open: 0, parked: 0, done: 0, epics: [] }]),
  )
  const order = [...OPEN, 'backlog', 'done']
  for (const col of order) {
    const c = board.columns.find((x) => x.column === col)
    for (const card of c?.cards ?? []) {
      const p = by.get(card.project_key)
      if (!p) continue
      if (OPEN.includes(col)) p.open++
      else if (col === 'backlog') p.parked++
      else p.done++
      p.epics.push({ key: card.key, title: card.title, column: col })
    }
  }
  return [...by.values()]
}

// The rows of every stage; null when the read failed or the body is not the counts envelope.
function evidenceCount(body: EvidenceResponse | FormatResponse | null): number | null {
  const c = body && typeof body === 'object' && !Array.isArray(body) ? body.counts : null
  if (!c || typeof c !== 'object') return null
  return Object.values(c).reduce((a: number, n) => a + (typeof n === 'number' ? n : 0), 0)
}

export function useNav(): Nav {
  const [nav, setNav] = useState(EMPTY)
  const [sources, setSources] = useState<Source[]>([])
  const [tick, setTick] = useState(0)
  useEffect(() => {
    const h = () => setTick((t) => t + 1)
    // Back on the tab (#35): the counts re-read too.
    const shown = () => { if (document.visibilityState === 'visible') h() }
    window.addEventListener('hashchange', h)
    window.addEventListener(REFRESH_EVENT, h)
    document.addEventListener('visibilitychange', shown)
    return () => {
      window.removeEventListener('hashchange', h)
      window.removeEventListener(REFRESH_EVENT, h)
      document.removeEventListener('visibilitychange', shown)
    }
  }, [])
  useEffect(() => {
    let live = true
    void Promise.all([
      read<Project[]>('/api/projects'),
      read<BoardResponse>('/api/board'),
      read<NeedsYouPage | NeedsYouRow[]>('/api/needs-you?limit=1'),
      read<UnfiledRow[]>('/api/unfiled'),
      read<StalledRow[]>('/api/stalled'),
      read<EvidenceResponse>('/api/evidence'),
      read<FormatResponse>('/api/format'),
    ]).then(([projects, board, needsRows, unfiledRows, stalledRows, evidenceBody, formatBody]) => {
      if (!live) return
      const now = nowSeconds()
      const ur = rows(unfiledRows)
      const sr = rows(stalledRows)
      // The server counts the rows that are not `later` over the whole list, whatever the page size.
      // A bare array (older server) counts its non-later rows; the paged envelope carries the count.
      const needs = Array.isArray(needsRows) ? needsRows.filter((r) => r.ask_kind !== 'later').length
        : needsRows && typeof needsRows.to_answer === 'number' ? needsRows.to_answer : null
      const unfiled = ur ? ur.filter((r) => isOpenItem(r) && now - r.last_activity_at <= UNFILED_WINDOW).length : null
      setNav({
        needs,
        unfiled,
        inbox: needs === null || unfiled === null ? null : needs + unfiled,
        evidence: evidenceCount(evidenceBody),
        format: evidenceCount(formatBody),
        stalled: sr ? sr.filter((r) => !r.untouched).length : null, // the fold's quiet issues are no alarm (loopboard#64)
        projects: buildProjects(rows(projects), board),
      })
    })
    return () => { live = false }
  }, [tick])
  // On its own: a source turns quiet by the clock, so an open page re-reads it every minute while it is visible.
  const loadSources = useCallback(async () => {
    const d = await read<{ sources: Source[] }>('/api/sources')
    if (Array.isArray(d?.sources)) setSources(d.sources)
  }, [])
  useEffect(() => { void loadSources() }, [loadSources, tick])
  useLiveRefresh(loadSources, true, SOURCES_REFRESH_MS)
  return { ...nav, sources }
}
